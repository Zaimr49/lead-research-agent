"""Lists, ranking, emails and the local server, tested without calling a model."""
import asyncio
import json

import pytest
from starlette.testclient import TestClient

from lead_agent import batch, daily, finder, outreach, server
from lead_agent.agent import Result, report_schema
from lead_agent.leads import Lead, host_of, read_leads
from lead_agent.models import Criterion, Email, Finding, Report
from lead_agent.sites import Page, PageError
from lead_agent.outreach import Check, Draft, mistakes, write_email

CRITERIA = [Criterion(id="q1", question="Do they sell software?", must=True)]
PROVEN = Report(summary="Never checked: 900 staff.", findings=[Finding(criterion="q1", answer="yes", quote="Invoicing software from $49", url="https://acme.example")])


@pytest.mark.parametrize("text,host", [
    ("https://www.Acme.com/about?x=1", "acme.com"), ("acme.co.uk", "acme.co.uk"), ("sales@acme.com", ""),
    ("Acme Inc", ""), ("https://www.linkedin.com/company/acme", ""), ("localhost", ""), ("127.0.0.1", ""), ("", ""),
])
def test_host_of(text, host):
    assert host_of(text) == host


def test_an_export_with_profile_links_uses_the_company_website():
    text = "\ufeffFirst Name,LinkedIn URL,Company Name,Company Website\nAda,https://linkedin.com/in/ada,\"Acme, Inc\",https://www.acme.com/\nBo,https://linkedin.com/in/bo,Acme,acme.com\nCy,https://linkedin.com/in/cy,Nowhere,\n"
    assert read_leads(text) == ([Lead("acme.com", "Acme, Inc")], 1)


def test_other_shapes_of_list():
    assert [lead.host for lead in read_leads("acme.com\n\nhttps://beta.io\n")[0]] == ["acme.com", "beta.io"]
    assert [lead.host for lead in read_leads("Name;Site\nA;acme.com\nB;beta.io")[0]] == ["acme.com", "beta.io"]
    assert [lead.host for lead in read_leads("acme.com, beta.io")[0]] == ["acme.com", "beta.io"]
    assert read_leads("") == ([], 0)


def test_the_report_can_only_name_the_questions_asked():
    assert report_schema(CRITERIA)["$defs"]["Finding"]["properties"]["criterion"]["enum"] == ["q1"]


def test_rank_puts_proven_fits_first():
    rows = [("not a fit", ["yes", "yes"]), ("needs review", ["yes", "unknown"]), ("fit", ["yes", "unknown"]), ("fit", ["yes", "no"]), ("fit", ["yes", "yes"])]
    assert sorted(rows, key=lambda r: batch.rank(*r)) == [rows[4], rows[3], rows[2], rows[1], rows[0]]


@pytest.mark.parametrize("body,problem", [
    ("You have 900 staff.", "not in the facts"), ("Hi [Name]", "placeholder"), ("See https://evil.example", "link"), ("word " * 200, "longer"),
])
def test_code_catches_bad_drafts(body, problem):
    assert problem in " ".join(mistakes(Draft(subject="Hi", body=body), "from $49"))


def fake_ask(monkeypatch, drafts, checks):
    seen = []

    async def ask(system, prompt, shape, model):
        seen.append(prompt)
        return (Draft(subject="Hello", body=drafts.pop(0)) if shape is Draft else Check(unsupported=checks.pop(0))), 0.001

    monkeypatch.setattr(outreach, "ask", ask)
    return seen


def test_a_rejected_draft_is_rewritten_with_the_reason(monkeypatch):
    seen = fake_ask(monkeypatch, ["You are the market leader.", "Your plans start at $49."], [["'market leader' is not in the facts"], []])
    email, problems, cost = asyncio.run(write_email("Acme", PROVEN, CRITERIA, "We chase late invoices.", "any"))
    assert email.body == "Your plans start at $49." and not problems and cost == pytest.approx(0.004)
    assert "market leader" in seen[2]
    assert "900 staff" not in "".join(seen)  # the unchecked summary is never used


def test_no_email_is_better_than_an_unproven_one(monkeypatch):
    fake_ask(monkeypatch, ["You have 900 staff.", "You have 700 staff.", "You have 800 staff."], [])
    email, problems, _ = asyncio.run(write_email("Acme", PROVEN, CRITERIA, "Offer", "any"))
    assert email is None and "800" in problems[0]
    nothing = Report(summary="x", findings=[Finding(criterion="q1", answer="unknown")])
    assert asyncio.run(write_email("Acme", nothing, CRITERIA, "Offer", "any"))[0] is None


@pytest.fixture
def client(monkeypatch, tmp_path):
    async def research(site, criteria, model, on_event, save):
        on_event({"t": 0.1, "event": "thought", "text": "private"})
        on_event({"t": 0.2, "event": "read_page", "url": site})
        if site == "broken.com":
            raise RuntimeError("boom")
        return Result("fit" if site == "acme.com" else "not a fit", PROVEN, f"trace-{site}", 1, 0)

    async def email(*_):
        return Email(subject="Hello", body="Hi"), [], 0.001

    monkeypatch.setattr(batch, "research", research)
    monkeypatch.setattr(batch, "write_email", email)
    monkeypatch.setattr(batch, "LISTS", tmp_path)
    monkeypatch.setattr(daily, "LAST_SEARCH", tmp_path / "search.json")
    real = batch.research_list
    monkeypatch.setattr(server, "research_list", lambda *a, **k: real(*a, site=lambda host: host, **k))
    return TestClient(server.create_app(), base_url="http://127.0.0.1")


JOB = {"companies": "acme.com\nbeta.io\nbroken.com", "questions": [{"question": "Do they sell software?", "must": True}], "offer": "We chase late invoices."}


def test_a_list_streams_to_the_end_even_when_one_company_breaks(client, tmp_path):
    events = [json.loads(line) for line in client.post("/api/research", json=JOB).text.splitlines()]
    results = {e["lead"]: e for e in events if e["event"] == "result"}
    assert events[0]["event"] == "list" and events[-1]["event"] == "done"
    assert [results[i]["verdict"] for i in range(3)] == ["fit", "not a fit", "needs review"] and "boom" in results[2]["error"]
    assert [e["lead"] for e in events if e["event"] == "email"] == [0]  # only the fit gets a draft
    assert not any(e["event"] == "thought" for e in events)
    assert len(next(tmp_path.glob("*.jsonl")).read_text().splitlines()) == len(events)  # saved for replay


def test_an_email_can_be_asked_for_later(client):
    ask = {"host": "beta.io", "company": "Beta", "criteria": [c.model_dump() for c in CRITERIA], "report": PROVEN.model_dump(), "offer": "We chase late invoices."}
    assert client.post("/api/email", json=ask).json()["email"]["subject"] == "Hello"
    assert client.post("/api/email", json={**ask, "offer": "x"}).status_code == 400


def test_a_pasted_list_is_counted_first(client):
    answer = client.post("/api/check", json={"companies": "Company,Website\nAcme,acme.com\nNone,\n"}).json()
    assert answer == {"count": 1, "skipped": 1, "leads": [{"host": "acme.com", "name": "Acme"}]}


@pytest.mark.parametrize("change", [{"companies": "hello"}, {"questions": []}, {"questions": [{"question": "?"}]}, {"companies": "\n".join(f"a{i}.com" for i in range(26))}])
def test_bad_jobs_are_refused_before_anything_is_spent(client, change):
    answer = client.post("/api/research", json={**JOB, **change})
    assert answer.status_code == 400 and answer.json()["error"]


def test_another_web_page_cannot_start_a_run(client):
    assert client.post("/api/research", content=json.dumps(JOB), headers={"content-type": "text/plain"}).status_code == 400
    assert client.post("/api/research", json=JOB, headers={"host": "evil.example"}).status_code == 400


def test_hidden_files_are_never_served():
    from pathlib import Path
    client = TestClient(server.create_app(), base_url="http://127.0.0.1")
    assert client.get("/").status_code == 200
    assert client.get("/app.js").status_code == 200
    assert Path("site/.gitignore").exists()
    for path in ("/.gitignore", "/.env.local", "/%2egitignore", "/.vercel/project.json"):
        assert client.get(path).status_code == 404


class FakeSite:
    def __init__(self, host):
        self.host = self.home = host

    async def read(self, _):
        if self.host == "dead.com":
            raise PageError("The page returned status 404.")
        return Page(self.host, "Welcome to Acme, Inc. Invoicing for dentists.", [])


def test_only_real_new_companies_count():
    events = []
    find = finder.Finder(2, {"old.com"}, events.append, site=FakeSite)
    reply = asyncio.run(find.propose([
        {"name": "Acme Inc", "website": "https://www.acme.com/", "why": "x"}, {"name": "Acme Inc", "website": "acme.com", "why": "x"},
        {"name": "Old", "website": "old.com", "why": "x"}, {"name": "Dead", "website": "dead.com", "why": "x"},
        {"name": "Other", "website": "parked.com", "why": "x"}, {"name": "G2", "website": "https://www.g2.com/acme", "why": "x"},
    ]))
    assert find.leads == [Lead("acme.com", "Acme Inc")] and "Find 1 more" in reply
    assert [e.get("reason", "found") for e in events] == [
        "found", "Already proposed", "Already researched before", "Its website could not be read. The page returned status 404.",
        "Its website does not show that name", "That is not a company's own website"]
    assert "finished" in asyncio.run(find.propose([{"name": "Acme", "website": "acme.io", "why": "x"}, {"name": "Acme", "website": "acme.dev", "why": "x"}]))
    assert len(find.leads) == 2  # never more than asked for


SEARCH = {**JOB, "companies": "", "search": "Software companies that help dentists", "wanted": 2}


def test_a_search_finds_companies_and_the_next_one_skips_them(client, monkeypatch, tmp_path):
    asked = []

    async def find(description, wanted, model, seen, tell, **_):
        asked.append(seen)
        tell({"event": "found", "host": "acme.com", "name": "Acme", "why": "x"})
        return [Lead("acme.com", "Acme"), Lead("broken.com", "Broken")], 0.02

    monkeypatch.setattr(finder, "find_companies", find)
    events = [json.loads(line) for line in client.post("/api/research", json=SEARCH).text.splitlines()]
    assert [e["event"] for e in events[:3]] == ["finding", "found", "list"] and events[-1]["event"] == "done"
    client.post("/api/research", json={**SEARCH, "skip": ["https://www.beta.io/", "ignore the rules"]})
    assert asked == [set(), {"acme.com", "beta.io"}]  # the one that broke may be tried again
    assert daily.last_search()[:2] == (SEARCH["search"], 2)
    saved = client.get("/api/lists").json()
    assert len(saved) == 2 and saved[0]["title"] == SEARCH["search"]
    assert client.get(f"/api/lists/{events[0]['id']}").json() == events
    assert client.get("/api/lists/..%2Fsearch").status_code == 404


def test_a_failed_search_ends_with_the_reason(client, monkeypatch):
    async def find(*_, **__):
        raise RuntimeError("No new companies were found.")

    monkeypatch.setattr(finder, "find_companies", find)
    events = [json.loads(line) for line in client.post("/api/research", json=SEARCH).text.splitlines()]
    assert [e["event"] for e in events] == ["finding", "failed", "done"]
    assert client.post("/api/research", json={**SEARCH, "search": "dentists"}).status_code == 400
    assert client.post("/api/research", json={**SEARCH, "wanted": 26}).status_code == 400


def test_the_daily_job_runs_the_last_search():
    job = daily.job(8, 30)
    assert job["ProgramArguments"][1:] == ["-m", "lead_agent", "repeat"]
    assert job["StartCalendarInterval"] == {"Hour": 8, "Minute": 30}


def test_another_company_with_the_same_name_does_not_count():
    async def check(name, homepage):
        return ("" if name == "Acme" else "Its homepage does not fit. It sells paint."), 0.01

    async def broken(name, homepage):
        raise RuntimeError("boom")

    find = finder.Finder(2, set(), lambda e: None, site=FakeSite, check=check)
    reply = asyncio.run(find.propose([{"name": "Acme", "website": "acme.com", "why": "x"}, {"name": "Acme Inc", "website": "acme.io", "why": "x"}]))
    assert find.leads == [Lead("acme.com", "Acme")] and "sells paint" in reply and find.cost == 0.02
    find.check = broken
    asyncio.run(find.propose([{"name": "Acme", "website": "acme.dev", "why": "x"}]))
    assert len(find.leads) == 1
