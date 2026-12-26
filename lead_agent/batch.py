"""Researches a list of companies at the same time and ranks them. It can find the companies first.

Everything that happens is one stream of events. The command line prints it, the
app draws it live, and the public page replays a saved one, so all three show the
same thing.
"""
import asyncio
import json
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import nullcontext

from . import finder
from .agent import DEFAULT_MODEL, Result, research
from .leads import Lead
from .models import Criterion
from .outreach import write_email
from .sites import LiveSite
from .trace import RUNS

AT_ONCE = 6
LISTS = RUNS / "lists"
SHOWN = {"read_page", "sent_back", "rejected", "accepted", "downgraded"}
ORDER = {"fit": 0, "needs review": 1, "not a fit": 2}


def rank(verdict: str, answers: list[str]) -> tuple[int, int, int]:
    """Lower is better: verdict, then most yes answers, then fewest unknowns."""
    return ORDER[verdict], -answers.count("yes"), answers.count("unknown")


async def email_event(company: str, result: Result, criteria: list[Criterion], offer: str, model: str) -> dict:
    try:
        email, problems, cost = await write_email(company, result.report, criteria, offer, model)
    except Exception as error:  # one failed draft must not lose the research
        return {"event": "email", "email": None, "problems": [f"{type(error).__name__}: {error}"], "cost": 0.0}
    return {"event": "email", "email": email.model_dump() if email else None, "problems": problems, "cost": round(cost, 4)}


async def research_list(leads: list[Lead], criteria: list[Criterion], offer: str = "", model: str = DEFAULT_MODEL,
                        results: dict[str, Result] | None = None, site=LiveSite,
                        search: str = "", wanted: int = 10, save: bool = True, searches: int = finder.MAX_SEARCHES,
                        seconds: float | None = None) -> AsyncIterator[dict]:
    """Yields events until every company is done. With `search`, it finds the companies itself. Stopping early cancels what is still running.

    `save` keeps the run on disk and skips companies found before. `seconds` ends the run in time, with what is finished by then.
    """
    began = time.monotonic()
    list_id = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
    if save:
        LISTS.mkdir(parents=True, exist_ok=True)
    events: asyncio.Queue[dict] = asyncio.Queue()
    gate = asyncio.Semaphore(AT_ONCE)
    finished: set[int] = set()

    async def one(number: int, lead: Lead) -> None:
        def tell(event: dict) -> None:
            events.put_nowait({**event, "lead": number})

        async with gate:
            tell({"event": "start"})
            result = await research(site(lead.host), criteria, model, on_event=lambda e: e["event"] in SHOWN and tell(e), save=save)
            if results is not None:
                results[result.trace_id] = result
            finished.add(number)
            answers = [f.answer for f in result.report.findings] if result.report else ["unknown"] * len(criteria)
            tell({"event": "result", "trace": result.trace_id, "verdict": result.verdict, "rank": rank(result.verdict, answers),
                  "report": result.report.model_dump() if result.report else None, "pages": result.pages_read,
                  "seconds": result.seconds, "cost": result.cost_usd, "error": result.error})
            if offer and result.verdict == "fit":
                tell({"event": "writing"})
                tell(await email_event(lead.name or lead.host, result, criteria, offer, model))

    async def everything() -> None:
        found, find_cost = leads, 0.0
        if search:
            events.put_nowait({"event": "finding", "id": list_id, "model": model, "search": search, "wanted": wanted})
            try:
                found, find_cost = await finder.find_companies(
                    search, wanted, model, finder.already_researched(LISTS) if save else set(), events.put_nowait,
                    searches=searches, seconds=seconds and seconds * 0.5)
            except Exception as error:
                events.put_nowait({"event": "failed", "error": str(error)})
                events.put_nowait({"event": "done"})
                return
        events.put_nowait({"event": "list", "id": list_id, "model": model, "offer": offer, "find_cost": find_cost,
                           "criteria": [c.model_dump() for c in criteria],
                           "leads": [{"host": lead.host, "name": lead.name} for lead in found]})
        tasks = [asyncio.create_task(one(i, lead)) for i, lead in enumerate(found)]
        try:
            await asyncio.wait(tasks, timeout=seconds and max(1, seconds - (time.monotonic() - began)))
        finally:
            for task in tasks:
                task.cancel()
        outcomes = await asyncio.gather(*tasks, return_exceptions=True)
        for number, outcome in enumerate(outcomes):
            late = isinstance(outcome, asyncio.CancelledError)
            if late and number in finished:  # only its email was still being written
                events.put_nowait({"event": "email", "lead": number, "email": None, "problems": ["There was no time left to write it."], "cost": 0})
            elif isinstance(outcome, BaseException):
                events.put_nowait({"event": "result", "lead": number, "trace": "", "verdict": "needs review",
                                   "rank": rank("needs review", ["unknown"] * len(criteria)), "report": None, "pages": 0, "seconds": 0, "cost": 0,
                                   "error": "There was no time left to finish this one." if late else f"{type(outcome).__name__}: {outcome}"})
        events.put_nowait({"event": "done"})

    work = asyncio.create_task(everything())
    try:
        with (LISTS / f"{list_id}.jsonl").open("a") if save else nullcontext() as saved:
            while True:
                event = await events.get()
                event["t"] = round(time.monotonic() - began, 2)
                if saved:
                    saved.write(json.dumps(event, ensure_ascii=False) + "\n")
                    saved.flush()
                yield event
                if event["event"] == "done":
                    return
    finally:
        work.cancel()
