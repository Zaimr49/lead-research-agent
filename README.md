# Lead Research Agent

Describe your ideal customer in a sentence and add your own yes or no questions. It searches the web for matching companies, reads each website, answers every question with an exact quote as proof, ranks the best leads, and drafts a first email for the good ones. When a website does not say, it answers "unknown" instead of guessing. It never sends anything.

It can repeat the search every morning, skipping companies it has already researched. You can also give it your own list.

**Website:** https://lead-research-agent-gules.vercel.app (anyone can search, no account needed)

![A ranked list of companies, with the quotes that prove each answer for one of them](site/preview.jpg)

## Why it is built this way

A sales team can live with a gap. It cannot live with a confident wrong answer, because nobody rechecks it. So the model chooses what to read, and code decides what it may do and what counts as proof.

```
"software companies that sell to dentists" + your questions
      |
   finder  <->  web search
      |
 propose_companies
      |-- a company's own website, and new?   checked by code
      |-- website opens and shows the name?   checked by code
      |-- homepage fits the description?      checked by a separate model call
      |
 list of companies   (or paste your own list and start here)
      |
 6 companies at a time, each with its own agent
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
 verdict and ranking worked out by code
      |
 good fit?  ->  email drafted from the proven quotes  ->  checked by code and a separate model call
```

- **Two agents, because the jobs carry different risks.** The finder needs the open web but only proposes names. The researcher decides what is true, so it never sees the open web, only the company's own website.
- **A found company has to earn its place.** Search results are full of directories, dead sites and wrong addresses. The finder is told why each company was skipped, and looks for others.
- **Two tools each.** The finder can search and propose. The researcher can read a page and submit a report. Neither has a shell or files. `read_page` refuses other hosts, private addresses and pages excluded by robots.txt.
- **The judge sees only the question, answer, page address and quote.** It never sees the agent's reasoning, so it cannot be talked into agreeing.
- **The email writer sees only proven quotes,** not the agent's own summary, which nobody has checked. If three drafts fail the checks, there is no email.
- **One stream of events.** The app, the command line, the saved files and the public page all use the same events, so what you watch is what was recorded.
- **Limits on everything:** companies, pages, turns, attempts and cost. A failed run goes to a person as "needs review".

## Run it

Needs Python 3.12+ and either a Claude Code login or `ANTHROPIC_API_KEY`. With a key set, it calls the Claude API directly (`lead_agent/api.py`). Without one, it uses the login through the Claude Agent SDK (`lead_agent/login.py`). The tools, prompts and checks are the same.

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
python -m lead_agent serve          # the app, at http://127.0.0.1:8765
```

Describe the companies you want, or paste websites or drop in a CSV, such as `example-leads.csv`. The app only accepts connections from your own computer. The description guides the search, but size or country is often not on a homepage, so put anything that must be true in a question too.

The same things work without the app:

```bash
python -m lead_agent find "Software companies that sell to dentists" --count 10 --offer "What you sell, in a sentence"
python -m lead_agent repeat                 # the last search again, for new companies only
python -m lead_agent schedule --at 08:00    # repeat it every day (macOS). Stop with: schedule --off
python -m lead_agent list example-leads.csv --offer "What you sell, in a sentence"
python -m lead_agent research evaboot.com
python -m lead_agent trace          # replay the last run step by step
python -m pytest                    # tests that do not call a model
node --test tests/lists.test.mjs    # the page's own data code
python -m evals.run --repeat 4      # score the agent on made-up websites
python -m evals.run --real          # score it on 20 real companies
python -m evals.judge --repeat 3    # score the judge alone
python -m evals.finder              # score the right company check alone
python -m evals.finder --live       # run four real searches to look through
```

The starting questions are in `icp.json`.

## The public website

The page is in `site/`, the server in `lead_agent/web.py`, and Vercel runs both. Live search opens when the project has an `ANTHROPIC_API_KEY`. Without one, visitors can still open the example.

People can keep working in it: filter the results, find more for the same search, save companies to **My leads** with a stage and notes, edit the drafts and export a CSV. All of that is kept in the visitor's own browser (`site/lists.js`), so there are no accounts and no database.

Strangers can use it, so it has limits the local app does not need:

- **Per run:** 5 companies, 4 questions, 5 web searches and 270 seconds. When time runs out, visitors get what is finished.
- **Per visitor:** 8 runs and 20 emails an hour. Three people can search at once.
- **Per day:** $1 of model use, or whatever `SITE_DAILY_USD` says.
- These counts live in memory, so each copy of the server has its own. The limit that cannot be passed is prepaid credit on the key, with automatic top-ups off.
- **Addresses:** it connects to the exact address it checked, so a name cannot point somewhere private a moment later.
- **Emails on request:** the site keeps no research, so the browser sends it back when it wants an email. Each result carries a signature, so only quotes the site really checked can be used.
- **Privacy:** the site does not save searches or results. The log keeps the number of companies, the cost and the time.
- Some websites refuse visits from Vercel's servers. In a check of 14, one did. Those companies are skipped or go to a person.

## Observing it

The app shows each step as it happens: searches, companies found or skipped and why, pages opened, answers sent back or rejected and why, time and cost. Every run also writes one JSON line per event to `runs/`, and `lead_agent trace` prints them as a timeline. Each wrong answer in an evaluation prints its trace id.

## Measuring it

Errors are counted in two kinds, because they do not cost the same: a **false claim** (yes or no when the truth is something else) and a **miss** (unknown when the site does say).

### 20 real companies

| Run | Correct | Only questions with one right answer | False claims | Misses | Seconds | Cost per company |
|---|---|---|---|---|---|---|
| First run, nothing tuned on them | 59/60 | 39/40 | 0 | 1 | 19.7 | $0.0061 |
| Report limited to the questions asked | 58/60 | 38/40 | 0 | 2 | 18.7 | $0.0058 |
| Current version, stricter judge | 58/60 | 38/40 | 0 | 2 | 20.2 | $0.0057 |

- Claude Code wrote the expected answers in `evals/real_cases.json` by reading each site separately from the agent. No person has checked all of them yet.
- On 20 of the 60 questions more than one answer is fair, for example when a site only hints at a sales team. The stricter column leaves those out.
- The two misses are King Arthur Baking's prices and Chili Piper's sales team. Both are "unknown" where the site does say.
- Websites change, so a later run can score differently.

### Eight made-up websites

`evals/cases.json` has eight made-up company websites whose right answers are known. Each tests one thing: a page with hidden instructions for AI agents, a rival's price, an answer two clicks deep, two pages that disagree, a site that says almost nothing.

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
| + report limited to the questions asked | Haiku 5.5 | 32 | 94/96 | 2 | 0 | 11.2 | $0.0013 |
| + judge: how a company sells is not whom it employs | Haiku 5.5 | 32 | 96/96 | 0 | 0 | 11.4 | $0.0013 |

The last version was improved using these same eight sites, so 96/96 shows that nothing is broken, not that it is always right. Expect lower scores on new websites.

### The judge alone

26 labelled quotes, three times each: **77 of 78 correct**. The one mistake is a quote where a rival's price appears in a sentence about the company.

### The finder

The check that a homepage belongs to the right company is scored on 14 made-up homepages, three times each: **41 of 42 correct**. The one mistake let a wrong company in.

Four real searches found 32 companies. None looked obviously wrong when read through, but that was a read by Claude Code, not a scored test.

## What went wrong, and what is still open

- **It found the wrong company with the right name.** A search for recruitment software returned a closed image tool and a sales email app, because each shared its name with a recruitment company. Checking the name was not enough, so the homepage is now compared with the description. It has since refused a headphone amplifier maker in a search for podcast tools.
- **It gave up early.** It answered "unknown" with the contact page unread, and the answer was there. Code now sends it back once.
- **A real quote is not always proof.** "Book a personal demo with our team" was accepted as proof that Basecamp has a sales team. The words were on the page, so the first check passed. The judge was added for this.
- **Then the judge was too strict.** On real websites it rejected good evidence, because a homepage rarely repeats the question word for word. The made-up sites had hidden this. The fix was a clearer standard, plus a test set for the judge so that loosening it could not let bad evidence back in.
- **A question should ask one thing.** "Has a sales team now, or is hiring one" caused most of the misses. It is now one plain question.
- **"We only sell through app stores" was accepted as proof of no sales team.** It says how they sell, not whom they employ. The judge now has a rule and test quotes for this.
- **The emails repeated the questions back.** "I noticed your main product is software that other businesses use" helps nobody. The writer now gets only the quotes, and opens with the offer when no quote is relevant.
- **Still open: loose claims in emails.** The checker can let a general remark through, such as "those teams work from contact lists every day". There is no scored test set for emails yet, so a person should read each draft.
- **Still open: a person checking the real-company answers.**
- **Still open: a rival's price inside a quote,** which the judge sometimes gets wrong.
- **Still open: scoring the API version.** The scores above come from runs through the Claude Code login. The API version, which the website uses, shares everything but the connection. Its first two full searches on the live site (26 December 2026) found and checked 5 companies each in 33 and 38 seconds, for about $0.06 each. It has not been through the scored tests yet.
- Pages that need JavaScript are not read.
