"""The public website: anyone can search, within limits. Vercel runs `app` from api/index.py.

Nothing about a visitor or their search is saved. The limits below live in memory, so a
second copy of the server has its own count. They slow people down. What cannot be passed
is the prepaid credit on the API key, with automatic top-ups turned off.
"""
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
from .batch import research_list
from .server import ROOT, Job, plan, read_json
from .models import load_criteria

MAX_COMPANIES = 5
MAX_QUESTIONS = 4
SEARCHES = 5  # web searches in one run
SECONDS = 270  # the host stops a request at 300
PER_HOUR = 4
AT_ONCE = 3
EXPECTED_USD = 0.10  # held back while a run is going, then replaced by what it cost


class VisitorJob(Job):
    companies: str = Field(default="", max_length=20_000)
    search: str = Field(default="", max_length=300)
    wanted: int = Field(default=MAX_COMPANIES, ge=1, le=MAX_COMPANIES)
    offer: str = Field(default="", max_length=300)


class Gate:
    """Who may start a run now."""

    def __init__(self, daily_usd: float, now=time.time):
        self.daily_usd, self.now = daily_usd, now
        self.visits: dict[str, deque[float]] = defaultdict(deque)
        self.running = 0
        self.day, self.spent = 0, 0.0

    def enter(self, visitor: str) -> str:
        """Why not, or "" and the run counts as started."""
        now = self.now()
        if now // 86400 != self.day:
            self.day, self.spent = now // 86400, 0.0
            self.visits.clear()
        recent = self.visits[visitor]
        while recent and recent[0] < now - 3600:
            recent.popleft()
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
            began, cost, fits, count = time.monotonic(), 0.0, 0, 0
            stream = research_list(leads, criteria, job.offer.strip(), model, search=job.search.strip(), wanted=job.wanted,
                                   save=False, searches=SEARCHES, seconds=SECONDS)
            try:
                async for event in stream:
                    cost += event.get("cost", 0) + event.get("find_cost", 0)
                    count += event["event"] == "result"
                    fits += event.get("verdict") == "fit"
                    yield json.dumps(event, ensure_ascii=False) + "\n"
            finally:
                gate.leave(cost)
                print(json.dumps({"run": "search" if job.search else "list", "companies": count, "good_fits": fits,
                                  "cost_usd": round(cost, 4), "seconds": round(time.monotonic() - began)}), flush=True)
                await stream.aclose()

        return StreamingResponse(lines(), media_type="application/x-ndjson", headers={"cache-control": "no-store", "x-accel-buffering": "no"})

    return Starlette(routes=[Route("/api/setup", setup), Route("/api/research", start, methods=["POST"])])
