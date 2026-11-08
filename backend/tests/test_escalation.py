from app.models import Message
from app.support import escalation
from tests.conftest import ADMIN, REFUND_Q, bearer, make_agent, parse_sse

OFF_TOPIC = "Volcano tourism itineraries in Iceland"


def chat(client, message, cid=None, headers=None):
    r = client.post("/api/chat", json={"message": message, "conversation_id": cid}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def status_of(client, cid):
    return client.get(f"/api/conversations/{cid}").json()


def test_asking_for_a_human_escalates_immediately_without_calling_the_llm(loaded, llm):
    body = chat(loaded, "I want to talk to a human")
    assert body["escalated"] and body["escalation_reason"] == "user_requested"
    assert body["answer"] == escalation.HANDOFFS["user_requested"]
    assert llm.calls == [], "no retrieval-augmented answer for a handoff"
    conv = status_of(loaded, body["conversation_id"])
    assert conv["status"] == "escalated" and conv["escalation_reason"] == "user_requested"
    assert [m["kind"] for m in conv["messages"]] == [None, "handoff"]


def test_frustration_escalates(loaded, llm):
    body = chat(loaded, "this is useless!!! you are the worst")
    assert body["escalated"] and body["escalation_reason"] == "frustration" and llm.calls == []


def test_greeting_and_thanks_get_fixed_replies_without_retrieval_or_llm(loaded, llm):
    hi = chat(loaded, "hello")
    assert hi["answer"] == escalation.GREETING_REPLY and not hi["escalated"] and hi["sources"] == []
    thanks = chat(loaded, "thanks!", hi["conversation_id"])
    assert thanks["answer"] == escalation.THANKS_REPLY and llm.calls == []
    kinds = [m["kind"] for m in status_of(loaded, hi["conversation_id"])["messages"]]
    assert kinds == [None, "canned", None, "canned"]


def test_greeting_followed_by_a_question_still_gets_a_grounded_answer(loaded, llm):
    assert chat(loaded, "hi, " + REFUND_Q)["sources"], "a greeting prefix must not bypass retrieval"
    assert llm.stream_calls


def test_second_consecutive_unanswered_question_offers_a_human(loaded, llm):
    first = chat(loaded, OFF_TOPIC)
    assert first["abstained"] and not first["escalated"]
    second = chat(loaded, "Volcano tourism packages and hotels in Iceland", first["conversation_id"])
    assert second["abstained"] and second["escalated"] and second["escalation_reason"] == "repeated_unanswered"
    assert second["answer"].endswith(escalation.HANDOFFS["repeated_unanswered"])
    assert status_of(loaded, first["conversation_id"])["status"] == "escalated"


def test_an_answered_question_resets_the_unanswered_streak(loaded, llm):
    a = chat(loaded, OFF_TOPIC)
    chat(loaded, REFUND_Q, a["conversation_id"])  # answered
    again = chat(loaded, "Volcano tourism packages and hotels in Iceland", a["conversation_id"])
    assert again["abstained"] and not again["escalated"]


def test_bot_stays_silent_once_escalated_and_message_is_still_stored(loaded, llm):
    cid = chat(loaded, "I need a human")["conversation_id"]
    llm.calls.clear()
    body = chat(loaded, REFUND_Q, cid)
    assert body["answer"] == "" and body["message_id"] is None and body["escalated"]
    assert llm.calls == []
    events = parse_sse(loaded.post("/api/chat/stream", json={"message": "hello?", "conversation_id": cid}).text)
    assert [k for k, _ in events] == ["meta", "escalated", "done"] and events[1][1]["waiting"] is True
    roles = [m["role"] for m in status_of(loaded, cid)["messages"]]
    assert roles == ["user", "assistant", "user", "user"]


def test_streaming_handoff_emits_escalated_event(loaded):
    events = parse_sse(loaded.post("/api/chat/stream", json={"message": "connect me to a real person"}).text)
    kinds = [k for k, _ in events]
    assert kinds == ["meta", "token", "escalated", "done"] and events[2][1]["reason"] == "user_requested"


def test_manual_escalation_button_is_idempotent_and_leaves_a_transcript_entry(loaded):
    cid = chat(loaded, REFUND_Q)["conversation_id"]
    for _ in range(2):
        assert loaded.post(f"/api/conversations/{cid}/escalate").json()["status"] == "escalated"
    handoffs = [m for m in status_of(loaded, cid)["messages"] if m["kind"] == "handoff"]
    assert len(handoffs) == 1


def test_full_agent_workflow(loaded, llm):
    agent = make_agent(loaded)
    cid = chat(loaded, "I want to talk to a human")["conversation_id"]

    queue = loaded.get("/api/agent/conversations", headers=agent).json()
    assert [q["id"] for q in queue] == [cid] and queue[0]["user_email"] == "user@example.com"
    assert queue[0]["escalation_reason"] == "user_requested" and queue[0]["assigned_agent_email"] is None

    detail = loaded.get(f"/api/agent/conversations/{cid}", headers=agent).json()
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant"]

    r = loaded.post(f"/api/agent/conversations/{cid}/reply", json={"content": "Hi, this is Sam. How can I help?"}, headers=agent)
    assert r.status_code == 201 and r.json()["role"] == "agent"
    assert loaded.get("/api/agent/conversations", headers=agent).json()[0]["assigned_agent_email"] == "agent@example.com"
    customer_view = status_of(loaded, cid)["messages"]
    assert customer_view[-1]["role"] == "agent" and customer_view[-1]["content"].startswith("Hi, this is Sam")

    resolved = loaded.post(f"/api/agent/conversations/{cid}/resolve", headers=agent).json()
    assert resolved["status"] == "resolved"
    assert loaded.get("/api/agent/conversations", headers=agent).json() == []
    assert len(loaded.get("/api/agent/conversations?status=resolved", headers=agent).json()) == 1
    assert loaded.post(f"/api/agent/conversations/{cid}/reply", json={"content": "late"}, headers=agent).status_code == 409
    assert loaded.post(f"/api/agent/conversations/{cid}/resolve", headers=agent).status_code == 409

    # the customer writes again: back to the bot, and the agent's words are not fed to the LLM as history
    body = chat(loaded, REFUND_Q, cid)
    assert not body["escalated"] and body["sources"]
    assert status_of(loaded, cid)["status"] == "open"
    sent = llm.stream_calls[-1][2]
    assert all("this is Sam" not in m.content for m in sent)


def test_agent_endpoint_edge_cases(loaded):
    agent = make_agent(loaded)
    cid = chat(loaded, REFUND_Q)["conversation_id"]  # not escalated
    assert loaded.post(f"/api/agent/conversations/{cid}/reply", json={"content": "hi"}, headers=agent).status_code == 409
    assert loaded.get("/api/agent/conversations/nope", headers=agent).status_code == 404
    assert loaded.post(f"/api/agent/conversations/{cid}/reply", json={"content": ""}, headers=agent).status_code == 422
    assert len(loaded.get("/api/agent/conversations?status=all", headers=agent).json()) == 1
    assert loaded.get("/api/agent/conversations?status=bogus", headers=agent).status_code == 422
    assert loaded.post(f"/api/agent/conversations/{cid}/reply", json={"content": "hi"}, headers=bearer("x")).status_code == 401


def test_admin_can_also_act_as_an_agent(loaded):
    cid = chat(loaded, "I want a human")["conversation_id"]
    assert loaded.post(f"/api/agent/conversations/{cid}/reply", json={"content": "Admin here"}, headers=ADMIN).status_code == 201
