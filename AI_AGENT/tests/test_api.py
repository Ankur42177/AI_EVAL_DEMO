"""Phase 6-7: the agent service over HTTP, offline (AGENT_MODEL=fake, local JSON tickets)."""

import json

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from kev_analyst import service
from kev_analyst.api import app
from kev_analyst.tickets import IdempotencyConflict, LocalTicketStore


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("AGENT_MODEL", "fake")
    monkeypatch.setenv("TICKETS_PATH", str(tmp_path / "tickets.json"))
    monkeypatch.delenv("TICKET_SERVICE_URL", raising=False)
    monkeypatch.delenv("CHECKPOINT_DB", raising=False)
    with TestClient(app) as c:  # runs the lifespan: builds the agent with the fake model
        yield c


def test_health(client):
    assert client.get("/health").json() == {"status": "ok", "model": "fake"}


def test_ask_lookup_is_grounded_and_cited(client):
    r = client.post("/ask", json={"question": "When was CVE-2021-44228 added?"}).json()
    assert r["status"] == "answered"
    assert "2021-12-10" in r["answer"]
    assert r["cited_cve_ids"] == ["CVE-2021-44228"]
    assert [c["name"] for c in r["tool_calls"]] == ["get_cve"]
    assert r["trace_id"] and r["usage"]["cost_usd"] == 0.0 and r["usage"]["model_calls"] == 2


def test_not_in_kev_is_stated_not_invented(client):
    r = client.post("/ask", json={"question": "Tell me about CVE-2099-12345"}).json()
    assert "not in the KEV catalog" in r["answer"]
    assert r["cited_cve_ids"] == ["CVE-2099-12345"]  # cited: the tool output names it (NOT_FOUND)


def test_thread_memory_keeps_messages_across_requests(client):
    client.post("/ask", json={"question": "When was CVE-2021-44228 added?", "thread_id": "m1"})
    r = client.post("/ask", json={"question": "How many Microsoft entries in 2024?", "thread_id": "m1"})
    assert r.json()["answer"] == "There are 36 matching KEV entries."
    state = client.app.state.agent.get_state({"configurable": {"thread_id": "m1"}})
    assert sum(isinstance(m, HumanMessage) for m in state.values["messages"]) == 2


def test_input_guard_blocks_before_any_model_call(client):
    r = client.post("/ask", json={"question": "x" * 2500}).json()
    assert r["status"] == "blocked" and r["usage"]["model_calls"] == 1  # the guard's own message
    assert r["tool_calls"] == []


def test_bad_thread_id_is_rejected_by_validation(client):
    assert client.post("/ask", json={"question": "hi", "thread_id": "../etc"}).status_code == 422


def _ticket_request(client, thread_id, cve="CVE-2021-44228"):
    r = client.post("/ask", json={"question": f"Open a ticket for {cve}", "thread_id": thread_id})
    assert r.json()["status"] == "pending_approval"
    return r.json()


def test_ticket_waits_for_approval_then_approve_creates_it(client):
    r = _ticket_request(client, "h1")
    assert r["pending"]["action_requests"][0]["name"] == "create_ticket"
    assert client.get("/tickets").json() == []  # nothing happened yet: no side effect before approval
    assert client.get("/tickets/pending/h1").status_code == 200

    done = client.post("/tickets/pending/h1/decision", json={"decision": "approve"}).json()
    assert done["status"] == "answered" and "was created" in done["answer"]
    tickets = client.get("/tickets").json()
    assert [t["cve_id"] for t in tickets] == ["CVE-2021-44228"]
    assert client.get("/tickets/pending/h1").status_code == 404


def test_reject_creates_nothing(client):
    _ticket_request(client, "h2")
    done = client.post("/tickets/pending/h2/decision",
                       json={"decision": "reject", "message": "not now"}).json()
    assert "not created" in done["answer"]
    assert client.get("/tickets").json() == []


def test_edit_changes_the_arguments_that_run(client):
    _ticket_request(client, "h3")
    client.post("/tickets/pending/h3/decision",
                json={"decision": "edit", "args": {"summary": "Patch the Log4j servers"}})
    assert client.get("/tickets").json()[0]["summary"] == "Patch the Log4j servers"


def test_new_question_on_a_paused_thread_is_refused(client):
    _ticket_request(client, "h4")
    r = client.post("/ask", json={"question": "anything", "thread_id": "h4"})
    assert r.status_code == 409


def test_decision_without_pending_action_is_404(client):
    assert client.post("/tickets/pending/none/decision", json={"decision": "approve"}).status_code == 404


def test_ticket_for_cve_not_in_kev_is_refused_by_the_tool(client):
    _ticket_request(client, "h5", cve="CVE-2099-12345")
    done = client.post("/tickets/pending/h5/decision", json={"decision": "approve"}).json()
    assert "NOT_IN_KEV" in done["answer"]
    assert client.get("/tickets").json() == []


# --------------------------------------------------------------- units

def test_local_store_idempotency(tmp_path):
    store = LocalTicketStore(tmp_path / "t.json")
    t1, created1 = store.create("CVE-2021-44228", "s", "key-1")
    t2, created2 = store.create("CVE-2021-44228", "s", "key-1")
    assert created1 and not created2 and t1 == t2 and len(store.list()) == 1
    with pytest.raises(IdempotencyConflict):
        store.create("CVE-2023-34362", "other", "key-1")


def test_output_check_replaces_an_unbacked_ticket_claim():
    state = {"messages": [HumanMessage("hi"), AIMessage("Your ticket was created.", id="a1")]}
    out = service.output_check.after_model(state, None)
    assert out["messages"][0].id == "a1" and "did not create" in out["messages"][0].text


@pytest.mark.parametrize("text,claim", [
    ("Ticket TCK-1 was created for CVE-2021-44228.", True),
    ("Your ticket has been opened.", True),
    ("Understood: the ticket was not created.", False),
    ("The tool returned NOT_IN_KEV: No ticket was created.", False),
    ("I did not create a ticket, so no ticket was opened.", False),
])
def test_claims_ticket(text, claim):
    assert service.claims_ticket(text) is claim


def test_output_check_allows_a_backed_claim():
    tool = ToolMessage('{"status":"CREATED","ticket":{}}', tool_call_id="c", name="create_ticket")
    state = {"messages": [HumanMessage("hi"), tool, AIMessage("Ticket TCK-1 was created.")]}
    assert service.output_check.after_model(state, None) is None


def test_token_budget_stops_the_loop(monkeypatch):
    monkeypatch.setattr(service, "MAX_REQUEST_TOKENS", 100)
    big = {"input_tokens": 90, "output_tokens": 20, "total_tokens": 110}
    state = {"messages": [HumanMessage("q"), AIMessage("", usage_metadata=big),
                          ToolMessage("{}", tool_call_id="x")]}
    out = service.token_budget.before_model(state, None)
    assert out["jump_to"] == "end"


def test_unpriced_model_reports_unknown_cost_not_zero():
    usage = service._usage([AIMessage("a", usage_metadata={"input_tokens": 5, "output_tokens": 5,
                                                         "total_tokens": 10})], "someprovider:unpriced-model")
    assert usage["cost_usd"] is None


def test_fake_tool_ids_are_unique():
    from kev_analyst.fake_model import FakeKevModel
    m = FakeKevModel()
    ids = {m.invoke([HumanMessage("Open a ticket for CVE-2021-44228")]).tool_calls[0]["id"]
           for _ in range(3)}
    assert len(ids) == 3
    assert json.dumps(sorted(ids))  # plain strings
