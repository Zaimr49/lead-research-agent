"""The public website: anyone can search, within limits. Vercel runs `app` from api/index.py.

Nothing about a visitor or their search is saved. The limits below live in memory, so a
second copy of the server has its own count. They slow people down. What cannot be passed
is the prepaid credit on the API key, with automatic top-ups turned off.
"""
import hashlib
import hmac
import json
import os
import time
from collections import defaultdict, deque

from pydantic import Field
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, StreamingResponse
from starlette.routing import Route

from .agent import DEFAULT_MODEL
from .batch import email_event, research_list
from .models import Criterion, Report, load_criteria
from .server import ROOT, EmailRequest, Job, check, plan, read_json

MAX_COMPANIES = 5
MAX_QUESTIONS = 4
SEARCHES = 5  # web searches in one run
SECONDS = 270  # the host stops a request at 300
PER_HOUR = 8
AT_ONCE = 3
EXPECTED_USD = 0.10  # held back while a run is going, then replaced by what it cost
EMAILS_PER_HOUR = 20
EMAIL_USD = 0.01


class VisitorJob(Job):
    companies: str = Field(default="", max_length=20_000)
    search: str = Field(default="", max_length=300)
    wanted: int = Field(default=MAX_COMPANIES, ge=1, le=MAX_COMPANIES)
    offer: str = Field(default="", max_length=300)


class VisitorEmail(EmailRequest):
    offer: str = Field(min_length=10, max_length=300)


def seal(host: str, criteria: list[Criterion], report: Report) -> str:
    """Marks research this site did. The site saves nothing, so the visitor's browser sends the
    research back when it wants an email, and only quotes that were really checked may be used."""
    secret = hashlib.sha256(b"research seal" + os.environ["ANTHROPIC_API_KEY"].encode()).digest()
    facts = json.dumps([host, [c.model_dump() for c in criteria], report.model_dump()], sort_keys=True)
    return hmac.new(secret, facts.encode(), hashlib.sha256).hexdigest()


class Gate:
    """Who may start a run now."""

    def __init__(self, daily_usd: float, now=time.time):
        self.daily_usd, self.now = daily_usd, now
        self.visits: dict[str, deque[float]] = defaultdict(deque)
        self.emails: dict[str, deque[float]] = defaultdict(deque)
        self.running = 0
        self.day, self.spent = 0, 0.0

    def _recent(self, visits: dict[str, deque[float]], visitor: str) -> tuple[float, deque[float]]:
        now = self.now()
        if now // 86400 != self.day:
            self.day, self.spent = now // 86400, 0.0
            self.visits.clear()
            self.emails.clear()
        recent = visits[visitor]
        while recent and recent[0] < now - 3600:
            recent.popleft()
        return now, recent

    def write(self, visitor: str) -> str:
        """The same, for one email."""
        now, recent = self._recent(self.emails, visitor)
        if len(recent) >= EMAILS_PER_HOUR:
            return f"You have used your {EMAILS_PER_HOUR} emails for this hour. Try again later."
        if self.spent + EMAIL_USD > self.daily_usd:
            return "Today's free use is used up. Come back tomorrow."
        recent.append(now)
        self.spent += EMAIL_USD
        return ""

    def enter(self, visitor: str) -> str:
        """Why not, or "" and the run counts as started."""
        now, recent = self._recent(self.visits, visitor)
        if len(recent) >= PER_HOUR:
            minutes = int((recent[0] + 3600 - now) // 60) + 1
            return f"You have used your {PER_HOUR} searches for this hour. You can search again in {minutes} minutes."
        if self.spent + EXPECTED_USD > self.daily_usd:
            return "Today's free searches are used up. Come back tomorrow."
        if self.running >= AT_ONCE:
            return "Other people are searching right now. Try again in a minute."
        recent.append(now)
        self.running += 1
        self.spent += EXPECTED_USD
        return ""

    def leave(self, cost: float) -> None:
        self.running -= 1
        self.spent += cost - EXPECTED_USD


def create_app(model: str = DEFAULT_MODEL, gate: Gate | None = None) -> Starlette:
    gate = gate or Gate(float(os.environ.get("SITE_DAILY_USD", "1")))

    async def setup(_: Request):
        return JSONResponse({
            "mode": "public", "open": bool(os.environ.get("ANTHROPIC_API_KEY")), "max_leads": MAX_COMPANIES, "max_questions": MAX_QUESTIONS,
            "criteria": [c.model_dump() for c in load_criteria(ROOT / "icp.json")],
        }, headers={"cache-control": "no-store"})

    async def start(request: Request):
        if not os.environ.get("ANTHROPIC_API_KEY"):
            return JSONResponse({"error": "Live search is not switched on yet."}, 503)
        try:
            job = await read_json(request, VisitorJob)
            leads, criteria = plan(job, MAX_COMPANIES, MAX_QUESTIONS)
        except ValueError as error:
            return JSONResponse({"error": str(error)}, 400)
        # Vercel sets this header itself, so a visitor cannot fake it.
        if refused := gate.enter(request.headers.get("x-real-ip", "unknown")):
            return JSONResponse({"error": refused}, 429)

        async def lines():
            began, cost, fits, count, hosts = time.monotonic(), 0.0, 0, 0, []
            stream = research_list(leads, criteria, job.offer.strip(), model, search=job.search.strip(), wanted=job.wanted,
                                   skip=job.skipped(), save=False, searches=SEARCHES, seconds=SECONDS)
            try:
                async for event in stream:
                    cost += event.get("cost", 0) + event.get("find_cost", 0)
                    count += event["event"] == "result"
                    fits += event.get("verdict") == "fit"
                    if event["event"] == "list":
                        hosts = [lead["host"] for lead in event["leads"]]
                    elif event.get("report") and event["event"] == "result":
                        event["seal"] = seal(hosts[event["lead"]], criteria, Report(**event["report"]))
                    yield json.dumps(event, ensure_ascii=False) + "\n"
            finally:
                gate.leave(cost)
                print(json.dumps({"run": "search" if job.search else "list", "companies": count, "good_fits": fits,
                                  "cost_usd": round(cost, 4), "seconds": round(time.monotonic() - began)}), flush=True)
                await stream.aclose()

        return StreamingResponse(lines(), media_type="application/x-ndjson", headers={"cache-control": "no-store", "x-accel-buffering": "no"})

    async def email(request: Request):
        if not os.environ.get("ANTHROPIC_API_KEY"):
            return JSONResponse({"error": "Live search is not switched on yet."}, 503)
        try:
            job = await read_json(request, VisitorEmail)
        except ValueError as error:
            return JSONResponse({"error": str(error)}, 400)
        if not hmac.compare_digest(job.seal.encode(), seal(job.host, job.criteria, job.report).encode()):
            return JSONResponse({"error": "This research is too old to write from. Check the company again."}, 400)
        if refused := gate.write(request.headers.get("x-real-ip", "unknown")):
            return JSONResponse({"error": refused}, 429)
        written = await email_event(job.company, job.report, job.criteria, job.offer.strip(), model)
        gate.spent += written["cost"] - EMAIL_USD
        print(json.dumps({"run": "email", "written": bool(written["email"]), "cost_usd": written["cost"]}), flush=True)
        return JSONResponse(written)

    return Starlette(routes=[
        Route("/api/setup", setup), Route("/api/check", check, methods=["POST"]),
        Route("/api/research", start, methods=["POST"]), Route("/api/email", email, methods=["POST"]),
    ])
