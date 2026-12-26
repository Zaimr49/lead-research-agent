"""Scores the agent on websites whose right answers are known.

python -m evals.run --repeat 4     eight made-up websites, each testing one problem
python -m evals.run --real         twenty real company websites, read live
"""
import argparse
import asyncio
import json
from pathlib import Path

from lead_agent.agent import DEFAULT_MODEL, research
from lead_agent.models import load_criteria
from lead_agent.sites import LiveSite, SavedSite, load_cases

HERE = Path(__file__).parent
AT_ONCE = 6


def real_cases():
    """Same shape as the made-up cases. Some sites fairly allow more than one answer."""
    return [{"name": c["site"], "site": LiveSite(c["site"]), "expected": c["expected"]} for c in load_cases(HERE / "real_cases.json")]


def accepted(expected):
    return expected if isinstance(expected, list) else [expected]


async def run_case(case, model, criteria, gate, judge):
    async with gate:
        result = await research(case.get("site") or SavedSite(case["home"], case["pages"]), criteria, model, use_judge=judge)
    answers = {f.criterion: f.answer for f in result.report.findings} if result.report else {}
    wrong = {
        k: {"expected": v, "got": answers.get(k, "none")}
        for k, v in case["expected"].items() if answers.get(k) not in accepted(v)
    }
    strict = [k for k, v in case["expected"].items() if len(accepted(v)) == 1]
    return {"case": case["name"], "wrong": wrong, "strict": len(strict), "strict_wrong": sum(k in wrong for k in strict), "rejected": result.rejected_reports, "pages": result.pages_read,
            "seconds": result.seconds, "cost": result.cost_usd, "trace": result.trace_id, "error": result.error}


def summarise(model, judge, rows, per_case):
    total = len(rows) * per_case
    wrong = [w for r in rows for w in r["wrong"].values()]
    # The costly mistake: stating yes or no when the truth is something else.
    false_claims = sum(w["got"] in ("yes", "no") for w in wrong)
    return {
        "model": model, "judge": judge, "runs": len(rows), "correct": f"{total - len(wrong)}/{total}",
        # Without the questions where more than one answer is fair.
        "correct_strict": f"{sum(r['strict'] - r['strict_wrong'] for r in rows)}/{sum(r['strict'] for r in rows)}",
        "false_claims": false_claims, "missed": len(wrong) - false_claims,
        "reports_rejected": sum(r["rejected"] for r in rows), "errors": sum(bool(r["error"]) for r in rows),
        "average_seconds": round(sum(r["seconds"] for r in rows) / len(rows), 1),
        "average_cost_usd": round(sum(r["cost"] for r in rows) / len(rows), 4),
    }


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", nargs="+", default=[DEFAULT_MODEL])
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--real", action="store_true", help="Use the twenty real websites")
    parser.add_argument("--no-judge", action="store_true", help="Turn off the second evidence check")
    args = parser.parse_args()
    criteria, cases = load_criteria(HERE.parent / "icp.json"), real_cases() if args.real else load_cases(HERE / "cases.json")
    gate = asyncio.Semaphore(AT_ONCE)
    report = []
    for model in args.models:
        rows = await asyncio.gather(*(run_case(c, model, criteria, gate, not args.no_judge) for c in cases for _ in range(args.repeat)))
        summary = summarise(model, not args.no_judge, rows, len(criteria))
        report.append({**summary, "cases": rows})
        print(json.dumps(summary, indent=2))
        for r in rows:
            if r["wrong"] or r["error"]:
                print(f"  {r['case']}: {json.dumps(r['wrong'])} {r['error']} (trace {r['trace']})")
    (HERE / ("real_results.json" if args.real else "results.json")).write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    asyncio.run(main())
