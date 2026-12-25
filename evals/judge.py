"""Scores the judge alone on labelled evidence. python -m evals.judge --repeat 3"""
import argparse
import asyncio
import json
from pathlib import Path

from lead_agent.agent import DEFAULT_MODEL
from lead_agent.judge import unsupported
from lead_agent.models import Finding, load_criteria

HERE = Path(__file__).parent


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--repeat", type=int, default=1)
    args = parser.parse_args()
    criteria, cases = load_criteria(HERE.parent / "icp.json"), json.loads((HERE / "judge_cases.json").read_text())
    gate = asyncio.Semaphore(6)

    async def check(case):
        async with gate:
            finding = Finding(criterion=case["criterion"], answer=case["answer"], quote=case["quote"], url="https://acme.example")
            weak, _ = await unsupported([finding], criteria, args.model)
        return case, weak.get(case["criterion"])

    results = await asyncio.gather(*(check(c) for c in cases for _ in range(args.repeat)))
    let_through = [(c, w) for c, w in results if not c["supported"] and w is None]
    too_strict = [(c, w) for c, w in results if c["supported"] and w is not None]
    summary = {"model": args.model, "checks": len(results), "correct": len(results) - len(let_through) - len(too_strict),
               "bad_evidence_accepted": len(let_through), "good_evidence_rejected": len(too_strict)}
    print(json.dumps(summary, indent=2))
    for case, why in let_through + too_strict:
        print(f"  {case['criterion']}={case['answer']}: {case['quote']} -> {why or 'accepted'}")
    (HERE / "judge_results.json").write_text(json.dumps(summary, indent=2) + "\n")


if __name__ == "__main__":
    asyncio.run(main())
