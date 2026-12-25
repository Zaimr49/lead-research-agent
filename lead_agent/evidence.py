"""Checks the agent's report against the pages it really read."""
import re

from .models import Criterion, Report
from .sites import Page

MIN_QUOTE = 12
STRAIGHT = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "–": "-", "—": "-", "\u00a0": " "})


def normal(text: str) -> str:
    return re.sub(r"\s+", " ", text.translate(STRAIGHT)).strip().casefold()


def problems(report: Report, criteria: list[Criterion], pages: dict[str, Page]) -> list[str]:
    """Everything wrong with the report, worded so the agent can fix it."""
    found = []
    wanted, given = [c.id for c in criteria], [f.criterion for f in report.findings]
    if sorted(wanted) != sorted(given):
        found.append(f"Answer each criterion exactly once: {', '.join(wanted)}.")
    # A page can be cited by the address asked for or the one it redirected to.
    by_url = {u.rstrip("/"): page for asked, page in pages.items() for u in (asked, page.url)}
    for f in report.findings:
        if f.answer == "unknown":
            continue
        page = by_url.get(f.url.rstrip("/"))
        if page is None:
            found.append(f"{f.criterion}: you have not read {f.url or 'any page for this'}. Read it first or answer unknown.")
        elif len(f.quote.strip()) < MIN_QUOTE:
            found.append(f"{f.criterion}: the quote is too short to prove anything. Quote the full phrase.")
        elif normal(f.quote) not in normal(page.text):
            found.append(f"{f.criterion}: those exact words are not on {f.url}. Copy them exactly or answer unknown.")
    return found
