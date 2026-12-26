"""python -m lead_agent serve | list leads.csv | research example.com | trace [run id]"""
import argparse
import asyncio
import sys
from pathlib import Path

from .agent import DEFAULT_MODEL, research
from .batch import research_list
from .leads import MAX_LEADS, read_leads
from .models import load_criteria
from .sites import LiveSite
from .trace import RUNS, show


async def print_list(args, criteria) -> None:
    leads, skipped = read_leads(Path(args.file).read_text(encoding="utf-8-sig"))
    if not leads:
        sys.exit("No company websites were found in that file.")
    print(f"{len(leads)} companies found, {skipped} without a website. Researching {min(len(leads), MAX_LEADS)}.")
    leads, done, emails = leads[:MAX_LEADS], [], {}
    async for event in research_list(leads, criteria, args.offer, args.model):
        if event["event"] == "result":
            done.append(event)
            print(f"  {event['t']:6.1f}s  {leads[event['lead']].host}: {event['verdict']}")
        elif event["event"] == "email" and event["email"]:
            emails[event["lead"]] = event["email"]
    print("\nRanked")
    for place, event in enumerate(sorted(done, key=lambda e: (e["rank"], e["lead"])), 1):
        answers = [f["answer"] for f in event["report"]["findings"]] if event["report"] else []
        print(f"{place:3}. {leads[event['lead']].host:<28} {event['verdict']:<13} {', '.join(answers) or event['error']}")
        if email := emails.get(event["lead"]):
            print(f"\n     Subject: {email['subject']}\n     " + email["body"].replace("\n", "\n     ") + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(prog="lead_agent")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("research", help="Research one company")
    run.add_argument("website")
    run.add_argument("--criteria", default="icp.json")
    run.add_argument("--model", default=DEFAULT_MODEL)
    many = commands.add_parser("list", help="Research and rank a CSV file or a text file of websites")
    many.add_argument("file")
    many.add_argument("--offer", default="", help="What you sell. Drafts a first email for each fit")
    many.add_argument("--criteria", default="icp.json")
    many.add_argument("--model", default=DEFAULT_MODEL)
    app = commands.add_parser("serve", help="Open the app on this computer")
    app.add_argument("--port", type=int, default=8765)
    app.add_argument("--model", default=DEFAULT_MODEL)
    replay = commands.add_parser("trace", help="Show what happened in a run (default: the last one)")
    replay.add_argument("run", nargs="?")
    args = parser.parse_args()

    if args.command == "trace":
        runs = sorted(RUNS.glob(f"{args.run or '*'}.jsonl"))
        sys.exit("No such run.") if not runs else print(show(runs[-1]))
        return

    if args.command == "serve":
        import uvicorn

        from .server import create_app
        print(f"Open http://127.0.0.1:{args.port} in your browser. Press Control+C to stop.", flush=True)
        uvicorn.run(create_app(args.model), host="127.0.0.1", port=args.port, log_level="warning")
        return

    criteria = load_criteria(args.criteria)
    if args.command == "list":
        asyncio.run(print_list(args, criteria))
        return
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
