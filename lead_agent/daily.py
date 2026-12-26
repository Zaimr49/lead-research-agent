"""Repeats the last search every morning, using macOS's own scheduler (launchd)."""
import json
import os
import plistlib
import subprocess
import sys
import uuid
from pathlib import Path

from .models import Criterion
from .trace import RUNS

LAST_SEARCH = RUNS / "search.json"
LABEL = "local.lead-research-agent.daily"
JOB = Path.home() / "Library/LaunchAgents" / f"{LABEL}.plist"


def remember(search: str, wanted: int, criteria: list[Criterion], offer: str) -> None:
    LAST_SEARCH.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps({"search": search, "wanted": wanted, "criteria": [c.model_dump() for c in criteria], "offer": offer}, indent=2)
    # Written aside, then swapped in, so two searches at once cannot leave a mixed file.
    draft = LAST_SEARCH.with_name(f"{uuid.uuid4().hex}.tmp")
    draft.write_text(text)
    draft.replace(LAST_SEARCH)


def last_search() -> tuple[str, int, list[Criterion], str]:
    if not LAST_SEARCH.exists():
        sys.exit("There is no search to repeat yet. Run one first, in the app or with: python -m lead_agent find")
    saved = json.loads(LAST_SEARCH.read_text())
    return saved["search"], saved["wanted"], [Criterion(**c) for c in saved["criteria"]], saved["offer"]


def job(hour: int, minute: int) -> dict:
    here = Path.cwd()
    return {
        "Label": LABEL,
        "ProgramArguments": [sys.executable, "-m", "lead_agent", "repeat"],
        "WorkingDirectory": str(here),
        "EnvironmentVariables": {"PATH": os.environ.get("PATH", "/usr/bin:/bin")},
        "StartCalendarInterval": {"Hour": hour, "Minute": minute},
        "StandardOutPath": str(here / RUNS / "daily.log"),
        "StandardErrorPath": str(here / RUNS / "daily.log"),
    }


def turn_off() -> bool:
    subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}/{LABEL}"], capture_output=True)
    was_on = JOB.exists()
    JOB.unlink(missing_ok=True)
    return was_on


def turn_on(at: str) -> None:
    hour, minute = map(int, at.split(":"))
    last_search()  # there must be something to repeat
    turn_off()
    JOB.parent.mkdir(parents=True, exist_ok=True)
    JOB.write_bytes(plistlib.dumps(job(hour, minute)))
    subprocess.run(["launchctl", "bootstrap", f"gui/{os.getuid()}", str(JOB)], check=True)
