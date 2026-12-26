"""Scores the finder. The homepage check alone, on labelled made-up homepages: python -m evals.finder
With --live, runs real searches and prints what was found, for a person to check."""
import argparse
import asyncio
import json
from pathlib import Path

from lead_agent.agent import DEFAULT_MODEL
from lead_agent.finder import find_companies, fits

HERE = Path(__file__).parent
SEARCHES = ["Small software companies that help recruitment agencies", "Software companies in Europe that help hotels",
            "Software companies that sell to dentists", "Companies that make tools for podcasters"]


async def homepages(repeat: int, model: str) -> None:
    cases = json.loads((HERE / "match_cases.json").read_text()) * repeat
    gate = asyncio.Semaphore(8)

    async def one(case):
        async with gate:
            problem, _ = await fits(case["description"], case["name"], case["homepage"], model)
        return (not problem) == case["matches"]

    right = await asyncio.gather(*(one(c) for c in cases))
    wrong = [c for c, ok in zip(cases, right) if not ok]
    summary = {"model": model, "checks": len(cases), "correct": sum(right), "wrong_company_accepted": sum(not c["matches"] for c in wrong),
               "right_company_refused": sum(c["matches"] for c in wrong)}
    (HERE / "match_results.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))
    for case in wrong:
        print(f"  {case['name']}: {case['why']}")


async def live(count: int, model: str) -> None:
    async def one(search):
        events = []
        leads, cost = await find_companies(search, count, model, set(), events.append)
        return search, leads, cost, events

    for search, leads, cost, events in await asyncio.gather(*(one(s) for s in SEARCHES)):
        print(f"\n{search}: {len(leads)} found, ${cost}")
        for event in events:
            if event["event"] == "found":
                print(f"  found    {event['name']} ({event['host']}): {event['why']}")
            elif event["event"] == "skipped":
                print(f"  skipped  {event['name']} ({event['host']}): {event['reason']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--count", type=int, default=8)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    args = parser.parse_args()
    asyncio.run(live(args.count, args.model) if args.live else homepages(args.repeat, args.model))
