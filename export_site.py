"""Builds the data for the public page from saved runs: python export_site.py <run id> [<run id> ...]"""
import json
import sys
from pathlib import Path

from lead_agent.models import Finding, load_criteria, verdict
from lead_agent.trace import RUNS

criteria = load_criteria("icp.json")
cases = {c["home"]: c for c in json.loads(Path("evals/cases.json").read_text())}


def load(run_id: str) -> dict:
    events = [json.loads(line) for line in (RUNS / f"{run_id}.jsonl").read_text().splitlines()]
    start, end = events[0], events[-1]
    report = next(e["report"] for e in reversed(events) if "report" in e)
    case = cases.get(start["company"])
    return {
        "id": run_id,
        "company": start["company"].split("//")[-1],
        "test": case["why"] if case else None,
        "model": start["model"],
        "verdict": verdict(criteria, [Finding(**f) for f in report["findings"]]),
        "report": report,
        "seconds": end["seconds"],
        "cost": end["cost_usd"],
        "steps": [e for e in events[1:-1] if e["event"] != "thought"],
    }


data = {
    "criteria": [c.model_dump() for c in criteria],
    "runs": [load(run_id) for run_id in sys.argv[1:]],
    "evals": {k: v for k, v in json.loads(Path("evals/results.json").read_text())[0].items() if k != "cases"},
    "judge": json.loads(Path("evals/judge_results.json").read_text()),
}
Path("site/data.json").write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")
print([(r["company"], r["verdict"], len(r["steps"])) for r in data["runs"]])
