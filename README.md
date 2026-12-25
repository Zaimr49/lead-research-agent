# Lead Research Agent

Give it a company's website and a list of criteria. It reads the pages it needs, answers each criterion with an exact quote as proof, and says whether the lead is a fit. When the website does not say, it answers "unknown" instead of guessing.

**See recorded runs:** https://lead-research-agent-gules.vercel.app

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
python -m evals.judge --repeat 3    # score the judge alone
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
| + bug fixes | Haiku 5.5 | 32 | 93/96 | 0 | 3 | 14.1 | $0.0012 |
| + clearer questions and judge rules | Haiku 5.5 | 32 | 96/96 | 0 | 0 | 10.5 | $0.0013 |

The last version was improved using these same eight sites, so 96/96 shows that nothing is broken, not that it is always right. Expect lower scores on new websites.

The judge is also scored alone, on 20 labelled quotes checked three times each: **57 of 60 correct**. All 3 mistakes are the same quote, where a rival's price appears in a sentence about the company.

## What went wrong, and what is still open

- **It gave up early.** It answered "unknown" with the contact page unread, and the answer was there. Code now sends it back once.
- **A real quote is not always proof.** "Book a personal demo with our team" was accepted as proof that Basecamp has a sales team. The words were on the page, so the first check passed. The judge was added for this.
- **Then the judge was too strict.** On real websites it rejected good evidence, because a homepage rarely repeats the question word for word. The made-up sites had hidden this. The fix was a clearer standard, plus a test set for the judge so that loosening it could not let bad evidence back in.
- **A question should ask one thing.** "Has a sales team now, or is hiring one" caused most of the misses. It is now one plain question.
- **Still open: hand-labelled real websites.** Eight made-up sites are a small, tidy test. Real ones are messier.
- **Still open: rival names inside a quote,** which the judge gets wrong.
- Pages that need JavaScript are not read.
