"""python -m lead_agent serve | find "who" | list leads.csv | research example.com | repeat | schedule | trace [run id]"""
import argparse
import asyncio
import re
import sys
from pathlib import Path

from . import daily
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
    await follow(research_list(leads[:MAX_LEADS], criteria, args.offer, args.model))


async def follow(stream) -> None:
    """Prints what happens, then the ranked list."""
    leads, done, emails = [], [], {}
    async for event in stream:
        if event["event"] == "searched":
            print(f"  {event['t']:6.1f}s  Searched: {event['query']}")
        elif event["event"] == "found":
            print(f"  {event['t']:6.1f}s  Found {event['name']} ({event['host']}): {event['why']}")
        elif event["event"] == "skipped":
            print(f"  {event['t']:6.1f}s  Skipped {event['name']}: {event['reason']}")
        elif event["event"] == "failed":
            sys.exit(event["error"])
        elif event["event"] == "list":
            leads = [lead["host"] for lead in event["leads"]]
        elif event["event"] == "result":
            done.append(event)
            print(f"  {event['t']:6.1f}s  {leads[event['lead']]}: {event['verdict']}")
        elif event["event"] == "email" and event["email"]:
            emails[event["lead"]] = event["email"]
    print("\nRanked")
    for place, event in enumerate(sorted(done, key=lambda e: (e["rank"], e["lead"])), 1):
        answers = [f["answer"] for f in event["report"]["findings"]] if event["report"] else []
        print(f"{place:3}. {leads[event['lead']]:<28} {event['verdict']:<13} {', '.join(answers) or event['error']}")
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
    find = commands.add_parser("find", help="Find companies that match a description, then research and rank them")
    find.add_argument("search", help='Such as "small software companies that sell to dentists"')
    find.add_argument("--count", type=int, default=10, choices=range(1, MAX_LEADS + 1), metavar=f"1-{MAX_LEADS}")
    find.add_argument("--offer", default="", help="What you sell. Drafts a first email for each fit")
    find.add_argument("--criteria", default="icp.json")
    find.add_argument("--model", default=DEFAULT_MODEL)
    again = commands.add_parser("repeat", help="Run the last search again, skipping companies already researched")
    again.add_argument("--model", default=DEFAULT_MODEL)
    timer = commands.add_parser("schedule", help="Repeat the last search every day (macOS)")
    timer.add_argument("--at", default="08:00", help="24-hour time, such as 08:00")
    timer.add_argument("--off", action="store_true", help="Stop the daily search")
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

    if args.command == "schedule":
        if args.off:
            print("The daily search is off." if daily.turn_off() else "The daily search was not on.")
        elif not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", args.at):
            sys.exit("Write the time like 08:00.")
        else:
            daily.turn_on(args.at)
            print(f"The last search will repeat every day at {args.at}. New lists appear in the app. To stop: python -m lead_agent schedule --off")
        return

    if args.command == "repeat":
        search, wanted, criteria, offer = daily.last_search()
        asyncio.run(follow(research_list([], criteria, offer, args.model, search=search, wanted=wanted)))
        return

    criteria = load_criteria(args.criteria)
    if args.command == "find":
        daily.remember(args.search, args.count, criteria, args.offer)
        asyncio.run(follow(research_list([], criteria, args.offer, args.model, search=args.search, wanted=args.count)))
        return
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
