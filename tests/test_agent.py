"""Everything around the model, tested without calling it."""
import asyncio

import pytest
from claude_agent_sdk import ResultMessage

from lead_agent import judge, llm
from lead_agent.agent import MAX_PAGES, Session
from lead_agent.models import Criterion, Finding, Report, verdict
from lead_agent.sites import LiveSite, PageError, SavedSite, parse
from lead_agent.trace import Trace

HOME = "https://acme.example"
CRITERIA = [Criterion(id="pricing", question="?"), Criterion(id="sales", question="?", must=True)]


@pytest.fixture
def session(tmp_path):
    pages = {HOME: "<p>Our “Team” plan is $49 per user.</p><a href='/about'>About</a>"}
    s = Session(SavedSite(HOME, pages), CRITERIA, Trace(tmp_path))
    asyncio.run(s.read_page(HOME))
    s.sent_back = True  # that rule has its own test
    return s


def submit(s, data):
    return asyncio.run(s.submit_report(data))


def report(quote="plan is $49 per user", url=HOME, answer="yes"):
    return {"summary": "x", "findings": [
        {"criterion": "pricing", "answer": answer, "quote": quote, "url": url},
        {"criterion": "sales", "answer": "unknown"},
    ]}


def test_unknown_with_unread_pages_is_sent_back_once(tmp_path):
    s = Session(SavedSite(HOME, {HOME: "<p>Hi</p><a href='/contact'>Contact</a>"}), CRITERIA[1:], Trace(tmp_path))
    asyncio.run(s.read_page(HOME))
    unknown = {"summary": "x", "findings": [{"criterion": "sales", "answer": "unknown"}]}
    assert HOME + "/contact" in submit(s, unknown)
    assert submit(s, unknown).startswith("Accepted")


def test_real_quote_is_accepted(session):
    assert submit(session, report()).startswith("Accepted")


def test_quote_check_ignores_curly_quotes_and_spacing(session):
    assert submit(session, report('our "team"  plan is $49')).startswith("Accepted")


@pytest.mark.parametrize("bad", [
    report("plan is $29 per user"), report(url=HOME + "/pricing"), report("$49"),
    {"summary": "x", "findings": []}, {"summary": "x"},
])
def test_unproven_reports_are_rejected(session, bad):
    assert submit(session, bad).startswith("Rejected")
    assert session.accepted is None


def test_after_three_bad_reports_the_claim_becomes_unknown(session):
    for _ in range(3):
        submit(session, report("made up words here"))
    assert [f.answer for f in session.accepted.findings] == ["unknown", "unknown"]


def test_judge_can_reject_a_real_quote_that_proves_nothing(session):
    async def judge(findings, criteria):
        return {"pricing": "Not a price."}, 0.001

    session.judge = judge
    assert "does not prove" in submit(session, report())
    for _ in range(2):
        submit(session, report())
    assert session.accepted.findings[0].answer == "unknown"


def test_page_can_be_cited_by_the_address_it_redirected_to(session):
    session.pages = {"https://acme.example/old": session.pages[HOME]}
    assert submit(session, report(url=HOME)).startswith("Accepted")
    assert session.rejected == 0


def test_an_answer_the_judge_skipped_does_not_pass(monkeypatch):
    async def answer(**_):
        yield ResultMessage(
            subtype="success", duration_ms=1, duration_api_ms=1, is_error=False, num_turns=1, session_id="x",
            structured_output={"rulings": [{"criterion": "sales", "supported": True, "reason": ""}]},
        )

    monkeypatch.setattr(llm, "query", answer)
    claims = [Finding(criterion=c.id, answer="yes", quote="q", url=HOME) for c in CRITERIA]
    weak, _ = asyncio.run(judge.unsupported(claims, CRITERIA, "any"))
    assert list(weak) == ["pricing"]


def test_page_limit(session):
    session.pages = {str(i): None for i in range(MAX_PAGES)}
    assert "limit" in asyncio.run(session.read_page(HOME + "/about"))


def test_missing_page_is_reported_to_the_agent(session):
    assert "404" in asyncio.run(session.read_page(HOME + "/nope"))


@pytest.mark.parametrize("url", ["http://evil.example/", "file:///etc/passwd", "http://127.0.0.1/"])
def test_live_site_refuses_other_hosts(url):
    with pytest.raises(PageError):
        asyncio.run(LiveSite("https://acme.example")._get(url))


def test_live_site_refuses_private_addresses():
    with pytest.raises(PageError, match="not public"):
        asyncio.run(LiveSite("http://127.0.0.1")._get("http://127.0.0.1/"))


def test_only_links_on_the_same_site_are_offered():
    page = parse(HOME, "<a href='/a#x'>a</a><a href='https://other.example'>b</a><script>no</script>")
    assert page.links == [HOME + "/a"] and "no" not in page.text


def test_verdict():
    def with_sales(answer):
        return verdict(CRITERIA, [Finding(criterion="sales", answer=answer)])
    assert [with_sales(a) for a in ("yes", "unknown", "no")] == ["fit", "needs review", "not a fit"]
