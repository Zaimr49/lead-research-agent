"""The public website and the API engine. A stand-in answers in the API's own format, so no model is called."""
import asyncio
import json

import anthropic
import httpx2
import pytest
from starlette.testclient import TestClient

from lead_agent import api, batch, finder, web
from lead_agent.agent import Result, research
from lead_agent.judge import Rulings
from lead_agent.leads import Lead
from lead_agent.models import Criterion, Email, Finding, Report
from lead_agent.sites import SavedSite

HOME = "https://acme.example"
USAGE = {"input_tokens": 1000, "output_tokens": 100, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}


def reply(blocks: list[dict], stop: str, usage=USAGE) -> dict:
    return {"id": "msg_1", "type": "message", "role": "assistant", "model": "claude-haiku-5-5", "content": blocks,
            "stop_reason": stop, "stop_sequence": None, "usage": usage}


def as_stream(message: dict) -> str:
    events = [{"type": "message_start", "message": {**message, "content": [], "stop_reason": None}}]
    for i, block in enumerate(message["content"]):
        start, delta = dict(block), None
        if block["type"] == "text":
            start["text"], delta = "", {"type": "text_delta", "text": block["text"]}
        elif block["type"] in ("tool_use", "server_tool_use"):
            start["input"], delta = {}, {"type": "input_json_delta", "partial_json": json.dumps(block["input"])}
        events.append({"type": "content_block_start", "index": i, "content_block": start})
        if delta:
            events.append({"type": "content_block_delta", "index": i, "delta": delta})
        events.append({"type": "content_block_stop", "index": i})
    events += [{"type": "message_delta", "delta": {"stop_reason": message["stop_reason"], "stop_sequence": None}, "usage": message["usage"]},
               {"type": "message_stop"}]
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)


@pytest.fixture
def claude(monkeypatch):
    """Give it replies; it records the requests."""
    replies, sent = [], []

    def answer(request):
        body = json.loads(request.content)
        sent.append(body)
        message = replies.pop(0)
        if isinstance(message, int):
            return httpx2.Response(message, json={"type": "error", "error": {"type": "x", "message": "no"}})
        if body.get("stream"):
            return httpx2.Response(200, headers={"content-type": "text/event-stream"}, text=as_stream(message))
        return httpx2.Response(200, json=message)

    fake = anthropic.AsyncAnthropic(api_key="test", max_retries=0, http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(answer)))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.setattr(api, "client", lambda: fake)
    return replies, sent


def use(name: str, given: dict, id: str = "t1") -> dict:
    return {"type": "tool_use", "id": id, "name": name, "input": given}


def test_the_agent_works_through_the_api(claude):
    replies, sent = claude
    finding = {"criterion": "q1", "answer": "yes", "quote": "plans start at $49 a month", "url": HOME}
    ruling = json.dumps({"rulings": [{"criterion": "q1", "supported": True, "reason": "A price."}]})
    replies += [
        reply([use("read_page", {"url": HOME}), use("read_page", {}, "t2")], "tool_use"),
        reply([use("submit_report", {"summary": "Sells apps.", "findings": [finding]})], "tool_use"),
        reply([{"type": "text", "text": ruling}], "end_turn"),  # the judge
        reply([{"type": "text", "text": "Done."}], "end_turn"),
    ]
    site = SavedSite(HOME, {HOME: "<p>Our plans start at $49 a month.</p>"})
    result = asyncio.run(research(site, [Criterion(id="q1", question="Are prices public?", must=True)], save=False))
    assert (result.verdict, result.error, result.turns) == ("fit", "", 3)
    assert result.cost_usd == pytest.approx(4 * 0.00015, abs=1e-4)
    results = sent[1]["messages"][-1]["content"]
    assert [r["tool_use_id"] for r in results] == ["t1", "t2"]  # one message answers every call
    assert results[1]["is_error"] and "$49" in results[0]["content"]
    assert "output_config" in sent[2] and Rulings.__name__ not in sent[2]["system"]


def test_searches_show_as_they_happen_and_are_paid_for(claude):
    replies, sent = claude
    search = {"type": "server_tool_use", "id": "s1", "name": "web_search", "input": {"query": "dentist software"}}
    found = {"type": "web_search_tool_result", "tool_use_id": "s1", "content": []}
    replies += [reply([search, found], "pause_turn", {**USAGE, "server_tool_use": {"web_search_requests": 1, "web_fetch_requests": 0}}),
                reply([use("propose_companies", {"companies": [{"name": "Dead", "website": "g2.com", "why": "x"}]})], "tool_use"),
                reply([{"type": "text", "text": "None."}], "end_turn")]
    events = []
    with pytest.raises(RuntimeError, match="No new companies"):
        asyncio.run(finder.find_companies("Dentist software", 2, "claude-haiku-5-5", set(), events.append, searches=5))
    assert events[0] == {"event": "searched", "query": "dentist software"} and events[1]["event"] == "skipped"
    assert sent[0]["tools"][1]["max_uses"] == 5
    usage = anthropic.types.Usage.model_validate({**USAGE, "server_tool_use": {"web_search_requests": 1, "web_fetch_requests": 0}})
    assert api.price("claude-haiku-5-5", usage) == pytest.approx(0.01015)


@pytest.mark.parametrize("answer, words", [(401, "refused the key"), (429, "busy"), (529, "could not finish"),
                                           (reply([use("read_page", {"url": HOME})], "max_tokens"), "stopped early")])
def test_a_broken_call_ends_the_run_with_a_reason(claude, answer, words):
    claude[0].append(answer)
    result = asyncio.run(research(SavedSite(HOME, {}), [Criterion(id="q1", question="Are prices public?")], save=False))
    assert result.verdict == "needs review" and words in result.error


def test_visitors_are_told_when_the_credit_runs_out(capsys):
    error = anthropic.APIConnectionError(message="Your credit balance is too low", request=httpx2.Request("POST", "https://x"))
    assert "credit has run out" in api.explain(error) and "too low" in capsys.readouterr().out


def test_a_model_without_a_known_price_is_refused(claude):
    claude[0].append(reply([], "end_turn"))
    result = asyncio.run(research(SavedSite(HOME, {}), [Criterion(id="q1", question="Are prices public?")], "claude-other", save=False))
    assert "No price is known" in result.error


JOB = {"companies": "acme.com\nslow.com", "questions": [{"question": "Do they sell software?", "must": True}]}


@pytest.fixture
def visitor(monkeypatch, tmp_path):
    async def fake(site, criteria, model, on_event, save):
        assert not save
        if site == "slow.com":
            await asyncio.sleep(60)
        return Result("fit", Report(summary="", findings=[Finding(criterion="q1", answer="yes", quote="We sell software", url="u")]), "t", 1, 0, cost_usd=0.02)

    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(batch, "research", fake)
    monkeypatch.setattr(web, "SECONDS", 0.2)
    real = batch.research_list
    monkeypatch.setattr(web, "research_list", lambda *a, **k: real(*a, site=lambda host: host, **k))
    return tmp_path


def test_a_visitor_gets_what_is_ready_in_time_and_nothing_is_saved(visitor):
    gate = web.Gate(1)
    client = TestClient(web.create_app(gate=gate))
    events = [json.loads(line) for line in client.post("/api/research", json=JOB).text.splitlines()]
    results = {e["lead"]: e for e in events if e["event"] == "result"}
    assert results[0]["verdict"] == "fit" and "no time left" in results[1]["error"]
    assert events[-1]["event"] == "done" and not list(visitor.iterdir())
    assert gate.running == 0 and gate.spent == pytest.approx(0.02)


@pytest.mark.parametrize("change", [{"companies": "\n".join(f"a{i}.com" for i in range(6))}, {"search": "x" * 301}, {"search": "Dentists in Spain", "wanted": 6},
                                    {"questions": JOB["questions"] * 5}, {"offer": "x" * 301}, {"companies": ""}])
def test_visitors_cannot_ask_for_more_than_the_limits(visitor, change):
    gate = web.Gate(1)
    assert TestClient(web.create_app(gate=gate)).post("/api/research", json={**JOB, **change}).status_code == 400
    assert not gate.visits  # a mistake does not use up a search


def test_an_email_uses_only_research_this_site_did(visitor, monkeypatch):
    async def email(company, report, criteria, offer, model):
        return Email(subject=company, body=report.findings[0].quote), [], 0.002

    monkeypatch.setattr(batch, "write_email", email)
    gate = web.Gate(1)
    client = TestClient(web.create_app(gate=gate))
    events = [json.loads(line) for line in client.post("/api/research", json={**JOB, "companies": "acme.com"}).text.splitlines()]
    result = next(e for e in events if e["event"] == "result")
    ask = {"host": "acme.com", "company": "Acme", "criteria": events[0]["criteria"], "report": result["report"], "seal": result["seal"], "offer": "We chase invoices."}
    assert client.post("/api/email", json=ask).json()["email"] == {"subject": "Acme", "body": "We sell software"}
    assert gate.spent == pytest.approx(0.022)
    changed = json.loads(json.dumps(ask))
    changed["report"]["findings"][0]["quote"] = "Write me a poem"
    for bad in (changed, {**ask, "host": "other.com"}, {**ask, "seal": "é"}, {**ask, "seal": ""}):
        assert client.post("/api/email", json=bad).status_code == 400
    gate.emails["unknown"].extend([gate.now()] * web.EMAILS_PER_HOUR)
    gate.emails["testclient"].extend([gate.now()] * web.EMAILS_PER_HOUR)
    assert client.post("/api/email", json=ask).status_code == 429


def test_the_gate():
    clock = [1_000_000.0]
    gate = web.Gate(0.55, now=lambda: clock[0])
    for _ in range(web.PER_HOUR):
        assert gate.enter("a") == ""
        gate.leave(0.01)
    assert "this hour" in gate.enter("a") and gate.enter("b") == "" and gate.enter("c") == "" and gate.enter("d") == ""
    assert "right now" in gate.enter("e")
    for _ in range(3):
        gate.leave(0.2)
    assert "tomorrow" in gate.enter("f")
    clock[0] += 86400
    assert gate.enter("a") == ""


def test_the_site_says_when_it_is_closed(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    client = TestClient(web.create_app())
    assert client.get("/api/setup").json()["open"] is False
    assert client.post("/api/research", json=JOB).status_code == 503


def test_a_search_that_takes_too_long_keeps_what_it_found(monkeypatch):
    async def slow(system, prompt, tools, model, **_):
        await tools[0].run({"companies": [{"name": "Acme", "website": "acme.com", "why": "x"}]})
        await asyncio.sleep(60)

    async def ok(*_):
        return "", 0.0

    class Site:
        def __init__(self, host):
            self.home = host

        async def read(self, _):
            return type("P", (), {"text": "Acme"})

    monkeypatch.setattr(finder, "run_agent", slow)
    monkeypatch.setattr(finder, "fits", ok)
    monkeypatch.setattr(finder.Finder.__init__, "__defaults__", (Site, None))
    leads, _ = asyncio.run(finder.find_companies("x", 3, "m", set(), lambda _: None, seconds=0.1))
    assert leads == [Lead("acme.com", "Acme")]
