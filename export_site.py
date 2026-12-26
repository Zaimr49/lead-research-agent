"""Builds the data for the public page from a saved list: python export_site.py <list id>"""
import json
import sys
from pathlib import Path

from lead_agent.batch import LISTS

EVALS = Path("evals")
events = [json.loads(line) for line in (LISTS / f"{sys.argv[1]}.jsonl").read_text().splitlines()]


def scores(name: str) -> dict:
    return {k: v for k, v in json.loads((EVALS / name).read_text())[0].items() if k != "cases"}


data = {
    "events": events,
    "scores": {
        "real": scores("real_results.json"),
        "made_up": scores("results.json"),
        "match": json.loads((EVALS / "match_results.json").read_text()),
        "judge": json.loads((EVALS / "judge_results.json").read_text()),
        "note": "Claude Code worked out the right answers for the real companies by reading their websites separately. Some questions there "
                "have more than one fair answer, so the second line leaves those out. The very first run scored 59 of 60. "
                "The made-up websites were used to improve the agent, so that score only shows nothing is broken.",
    },
}
Path("site/data.json").write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")
print(len(events), "events,", len(next(e for e in events if e["event"] == "list")["leads"]), "companies")
