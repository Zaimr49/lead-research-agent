"""The app, on this computer only: python -m lead_agent serve"""
import json
import re
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, StreamingResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from .agent import DEFAULT_MODEL
from . import batch, daily
from .batch import email_event, research_list
from .leads import MAX_LEADS, Lead, host_of, read_leads
from .models import Criterion, Report, load_criteria

ROOT = Path(__file__).parent.parent


class Question(BaseModel):
    question: str = Field(min_length=8, max_length=300)
    must: bool = False


class Job(BaseModel):
    companies: str = Field(default="", max_length=2_000_000)
    search: str = Field(default="", max_length=600)  # used instead of a list of companies
    wanted: int = Field(default=10, ge=1, le=MAX_LEADS)
    questions: list[Question] = Field(min_length=1, max_length=6)
    offer: str = Field(default="", max_length=600)
    skip: list[str] = Field(default=[], max_length=200)  # websites already in the visitor's list

    def skipped(self) -> frozenset[str]:
        return frozenset(filter(None, map(host_of, self.skip)))


class EmailRequest(BaseModel):
    host: str = Field(max_length=253)
    company: str = Field(max_length=80)
    criteria: list[Criterion] = Field(max_length=6)
    report: Report
    offer: str = Field(min_length=10, max_length=600)
    seal: str = Field(default="", max_length=64)


class PageFiles(StaticFiles):
    """The page's own files. Hidden files, such as .env, are never served."""

    def lookup_path(self, path: str):
        if any(part.startswith(".") and part != "." for part in path.split("/")):
            return "", None
        return super().lookup_path(path)


async def read_json(request: Request, shape):
    # A web page open in the same browser must not be able to start runs. Browsers
    # only send JSON across sites after asking, and this server never says yes.
    if request.headers.get("content-type", "").split(";")[0] != "application/json":
        raise ValueError("Send JSON.")
    try:
        return shape(**json.loads(await request.body()))
    except ValidationError as error:
        first = error.errors()[0]
        raise ValueError(f"{' '.join(map(str, first['loc']))}: {first['msg']}") from error
    except (ValueError, TypeError) as error:
        raise ValueError("Send JSON.") from error


async def check(request: Request):
    """What a pasted list or CSV contains, before anything is spent."""
    try:
        leads, skipped = read_leads(str(json.loads(await request.body())["companies"]))
    except (ValueError, KeyError, TypeError):
        return JSONResponse({"error": "Send JSON."}, 400)
    return JSONResponse({"count": len(leads), "skipped": skipped, "leads": [{"host": lead.host, "name": lead.name} for lead in leads[:500]]})


def plan(job: Job, most: int, questions: int = 6) -> tuple[list[Lead], list[Criterion]]:
    """The companies and questions in a job, or a ValueError that says what to fix."""
    search = job.search.strip()
    if search and len(search) < 10:
        raise ValueError("Describe the companies in a few more words.")
    leads = [] if search else read_leads(job.companies)[0]
    if not leads and not search:
        raise ValueError("No company websites were found in that list.")
    if len(leads) > most:
        raise ValueError(f"That is {len(leads)} companies. The limit is {most} at a time.")
    if len(job.questions) > questions:
        raise ValueError(f"The limit is {questions} questions.")
    return leads, [Criterion(id=f"q{i}", question=q.question.strip(), must=q.must) for i, q in enumerate(job.questions, 1)]


def create_app(model: str = DEFAULT_MODEL, criteria_path: Path = ROOT / "icp.json") -> Starlette:
    async def setup(_: Request):
        return JSONResponse({"mode": "local", "open": True, "max_leads": MAX_LEADS, "max_questions": 6, "criteria": [c.model_dump() for c in load_criteria(criteria_path)]})

    async def start(request: Request):
        try:
            job = await read_json(request, Job)
            leads, criteria = plan(job, MAX_LEADS)
        except ValueError as error:
            return JSONResponse({"error": str(error)}, 400)
        search = job.search.strip()
        if search:
            daily.remember(search, job.wanted, criteria, job.offer.strip())

        async def lines():
            stream = research_list(leads, criteria, job.offer.strip(), model, search=search, wanted=job.wanted, skip=job.skipped())
            try:
                async for event in stream:
                    yield json.dumps(event, ensure_ascii=False) + "\n"
            finally:
                await stream.aclose()

        return StreamingResponse(lines(), media_type="application/x-ndjson")

    async def email(request: Request):
        try:
            wanted = await read_json(request, EmailRequest)
        except ValueError as error:
            return JSONResponse({"error": str(error)}, 400)
        return JSONResponse(await email_event(wanted.company, wanted.report, wanted.criteria, wanted.offer, model))

    async def past(_: Request):
        """The newest saved lists, including the ones made overnight."""
        rows = []
        for path in sorted(batch.LISTS.glob("*.jsonl"), reverse=True)[:30]:
            with path.open() as saved:
                first = json.loads(saved.readline() or "{}")
            if first:
                rows.append({"id": path.stem, "title": first.get("search") or f"{len(first.get('leads', []))} companies"})
        return JSONResponse(rows)

    async def one_list(request: Request):
        path = batch.LISTS / f"{request.path_params['id']}.jsonl"
        if not re.fullmatch(r"[0-9a-f-]+", path.stem) or not path.exists():
            return JSONResponse({"error": "That list no longer exists."}, 404)
        return JSONResponse([json.loads(line) for line in path.read_text().splitlines()])

    return Starlette(
        routes=[
            Route("/api/setup", setup),
            Route("/api/check", check, methods=["POST"]),
            Route("/api/research", start, methods=["POST"]),
            Route("/api/email", email, methods=["POST"]),
            Route("/api/lists", past),
            Route("/api/lists/{id}", one_list),
            Mount("/", PageFiles(directory=ROOT / "site", html=True)),
        ],
        middleware=[Middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])],
    )
