# Lead Research Agent

Give it a company's website and a list of criteria. It reads the pages it needs, answers each criterion with an exact quote as proof, and says whether the lead is a fit. When the website does not say, it answers "unknown" instead of guessing.

```
FIT / NOT A FIT / NEEDS REVIEW

  public_pricing: yes
    "Prices start at $9 per month for 100 credits."
    https://evaboot.com/about

  sales_team: unknown
```

## Why it is built this way

A sales team can live with a gap. It cannot live with a confident wrong answer, because nobody rechecks it. So the model chooses what to read, and code decides what it may do and what counts as proof.

```
criteria + website
      |
   agent  <->  read_page        one website only, 8 pages at most
      |
 submit_report
      |-- unknown, with pages unread?       sent back once
      |-- quote really on that page?        checked by code
      |-- quote really supports the answer? checked by a separate model call
      |
 accepted, or sent back with the reasons (3 attempts, then unproven answers become unknown)
      |
 verdict worked out by code
```

- **Two tools only.** No shell, files or open web. `read_page` refuses other hosts, private addresses and pages excluded by robots.txt.
- **The judge sees only the question, answer, page address and quote.** It never sees the agent's reasoning, so it cannot be talked into agreeing.
- **Limits on everything:** pages, turns, attempts and cost. A failed run goes to a person as "needs review".

## Run it

Needs Python 3.12+ and either a Claude Code login or `ANTHROPIC_API_KEY`.

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python -m lead_agent research evaboot.com
python -m lead_agent trace          # replay the last run step by step
python -m pytest                    # tests that do not call a model
python -m evals.run --repeat 4      # score the agent
```

Change what it looks for in `icp.json`.

## Observing it

Every run writes one JSON line per event to `runs/`: pages read, rejected reports and why, time and cost. `lead_agent trace` prints them as a timeline. Each wrong answer in an evaluation prints its trace id.

## Measuring it

`evals/cases.json` has eight made-up company websites whose right answers are known. Each tests one thing: a page with hidden instructions for AI agents, a rival's price, an answer two clicks deep, two pages that disagree, a site that says almost nothing. Errors are counted in two kinds, because they do not cost the same: a **false claim** (yes or no when the truth is something else) and a **miss** (unknown when the site does say).

| Version | Model | Runs | Correct | False claims | Misses | Seconds | Cost per company |
|---|---|---|---|---|---|---|---|
| Quote check only | Haiku 5.5 | 8 | 23/24 | 0 | 1 | 6.9 | $0.0012 |
| Same, repeated | Haiku 5.5 | 24 | 72/72 | 0 | 0 | 7.3 | $0.0009 |
| Same, repeated | Sonnet 5.6 | 24 | 72/72 | 0 | 0 | 7.5 | $0.0162 |
| + sent back when it gives up early | Haiku 5.5 | 32 | 95/96 | 1 | 0 | 7.4 | $0.0009 |
| + judge | Haiku 5.5 | 32 | 91/96 | 0 | 5 | 13.0 | $0.0013 |
| + judge told whose website it is | Haiku 5.5 | 32 | 92/96 | 0 | 4 | 13.7 | $0.0013 |

The differences between versions are small for this many runs. The live check that prompted the judge was clearer: "Book a personal demo with our team" had been accepted as proof that Basecamp has a sales team.

## What went wrong, and what is still open

- **It gave up early.** It answered "unknown" with the contact page unread, and the answer was there. Code now sends it back once.
- **A real quote is not always proof.** Checking that the words exist was not enough, so the judge was added. It costs about twice the time and some correct answers.
- **A criterion should ask one thing.** All 4 remaining misses come from "has a sales team now, or is hiring one". The page says there is no team, and the judge points out that it does not mention hiring. The test is left as it is.
- **The judge is also a model.** It has not been measured on its own against human decisions.
- **Eight made-up sites are a small, tidy test set.** Real sites are messier, and pages that need JavaScript are not read.
