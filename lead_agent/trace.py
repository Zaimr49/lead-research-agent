"""One JSON line per event, so any run can be replayed step by step."""
import json
import time
import uuid
from collections.abc import Callable
from pathlib import Path

RUNS = Path("runs")


class Trace:
    def __init__(self, folder: Path = RUNS, on_event: Callable[[dict], object] | None = None, save: bool = True):
        self.id = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
        self._start = time.monotonic()
        self._on_event = on_event
        self.path = folder / f"{self.id}.jsonl" if save else None
        if self.path:
            folder.mkdir(parents=True, exist_ok=True)

    def add(self, event: str, **data) -> None:
        line = {"t": round(time.monotonic() - self._start, 2), "event": event, **data}
        if self.path:
            with self.path.open("a") as f:
                f.write(json.dumps(line, ensure_ascii=False) + "\n")
        if self._on_event:
            self._on_event(line)


def show(path: Path) -> str:
    rows = []
    for line in path.read_text().splitlines():
        item = json.loads(line)
        t, event = item.pop("t"), item.pop("event")
        detail = "  ".join(f"{k}={v if isinstance(v, str) else json.dumps(v)}" for k, v in item.items())
        rows.append(f"{t:7.2f}s  {event:<10} {detail[:300]}")
    return "\n".join(rows)
