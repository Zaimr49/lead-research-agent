"""python -m lead_agent research example.com   |   python -m lead_agent trace [run id]"""
import argparse
import asyncio
import sys

from .agent import DEFAULT_MODEL, research
from .models import load_criteria
from .sites import LiveSite
from .trace import RUNS, show


def main() -> None:
    parser = argparse.ArgumentParser(prog="lead_agent")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("research", help="Research one company")
    run.add_argument("website")
    run.add_argument("--criteria", default="icp.json")
    run.add_argument("--model", default=DEFAULT_MODEL)
    replay = commands.add_parser("trace", help="Show what happened in a run (default: the last one)")
    replay.add_argument("run", nargs="?")
    args = parser.parse_args()

    if args.command == "trace":
        runs = sorted(RUNS.glob(f"{args.run or '*'}.jsonl"))
        sys.exit("No such run.") if not runs else print(show(runs[-1]))
        return

    criteria = load_criteria(args.criteria)
    result = asyncio.run(research(LiveSite(args.website), criteria, args.model))
    print(f"\n{result.verdict.upper()}  {args.website}")
    if result.report:
        print(result.report.summary)
        for f in result.report.findings:
            print(f"\n  {f.criterion}: {f.answer}")
            if f.quote:
                print(f'    "{f.quote}"\n    {f.url}')
    if result.error:
        print(f"\nError: {result.error}")
    print(f"\n{result.pages_read} pages, {result.seconds}s, ${result.cost_usd}, {result.rejected_reports} rejected reports. Trace: {result.trace_id}")


if __name__ == "__main__":
    main()
