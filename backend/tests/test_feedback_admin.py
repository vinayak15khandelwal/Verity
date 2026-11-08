from tests.conftest import ADMIN, REFUND_Q, other_user, make_agent

OFF_TOPIC = "Volcano tourism itineraries in Iceland"


def chat(client, message, cid=None, headers=None):
    return client.post("/api/chat", json={"message": message, "conversation_id": cid}, headers=headers).json()


def test_feedback_is_stored_changed_not_duplicated_and_shown_back(loaded):
    body = chat(loaded, REFUND_Q)
    mid, cid = body["message_id"], body["conversation_id"]
    assert loaded.post(f"/api/messages/{mid}/feedback", json={"rating": "up"}).json()["rating"] == "up"
    assert loaded.post(f"/api/messages/{mid}/feedback", json={"rating": "down", "comment": "too vague"}).status_code == 200
    detail = loaded.get(f"/api/conversations/{cid}").json()
    assert [m["my_feedback"] for m in detail["messages"]] == [None, "down"]
    assert loaded.get("/api/admin/stats", headers=ADMIN).json()["feedback"] == {"up": 0, "down": 1}


def test_feedback_rules(loaded):
    body = chat(loaded, REFUND_Q)
    mid, cid = body["message_id"], body["conversation_id"]
    user_msg_id = loaded.get(f"/api/conversations/{cid}").json()["messages"][0]["id"]
    assert loaded.post(f"/api/messages/{user_msg_id}/feedback", json={"rating": "up"}).status_code == 404  # only answers
    assert loaded.post(f"/api/messages/{mid}/feedback", json={"rating": "meh"}).status_code == 422
    assert loaded.post(f"/api/messages/{mid}/feedback", json={"rating": "up", "comment": "x" * 1001}).status_code == 422
    assert loaded.post(f"/api/messages/{mid}/feedback", json={"rating": "up"}, headers=other_user(loaded)).status_code == 404
    assert loaded.post("/api/messages/nope/feedback", json={"rating": "up"}).status_code == 404


def test_stats_are_computed_from_real_activity(loaded):
    answered = chat(loaded, REFUND_Q)                                      # rag, answered
    chat(loaded, OFF_TOPIC)                                                # rag, abstained (retrieval gate)
    chat(loaded, "hello")                                                  # canned
    chat(loaded, "I want to talk to a human")                              # handoff / escalated
    loaded.post(f"/api/messages/{answered['message_id']}/feedback", json={"rating": "down", "comment": "slow"})
    s = loaded.get("/api/admin/stats", headers=ADMIN).json()

    assert s["totals"]["documents_ready"] == 2 and s["totals"]["users"] == 2 and s["totals"]["conversations"] == 4
    assert s["totals"]["user_messages"] == 4
    assert s["answers"]["rag_total"] == 2 and s["answers"]["abstained"] == 1 and s["answers"]["abstain_rate"] == 0.5
    assert s["answers"]["avg_latency_ms"] is not None and s["answers"]["avg_latency_ms"] >= 0
    assert s["intents"] == {"question": 2, "greeting": 1, "human_request": 1}
    assert s["conversations_by_status"] == {"open": 3, "escalated": 1}
    assert s["escalations_by_reason"] == {"user_requested": 1}
    assert s["top_unanswered"][0]["question"] == OFF_TOPIC and s["top_unanswered"][0]["count"] == 1
    assert s["recent_negative_feedback"][0]["comment"] == "slow" and s["recent_negative_feedback"][0]["question"] == REFUND_Q
    assert len(s["messages_per_day"]) == 14 and s["messages_per_day"][-1]["count"] == 4
    assert sum(d["count"] for d in s["messages_per_day"]) == 4


def test_stats_on_an_empty_system_do_not_divide_by_zero(client):
    s = client.get("/api/admin/stats", headers=ADMIN).json()
    assert s["answers"]["abstain_rate"] is None and s["answers"]["avg_latency_ms"] is None
    assert s["feedback"] == {"up": 0, "down": 0} and s["top_unanswered"] == []


def test_user_management(client):
    other = other_user(client, "someone@example.com")
    users = client.get("/api/admin/users", headers=ADMIN).json()
    assert {u["email"] for u in users} == {"admin@example.com", "user@example.com", "someone@example.com"}
    assert all("password" not in u for u in users)
    uid = next(u["id"] for u in users if u["email"] == "someone@example.com")
    assert client.patch(f"/api/admin/users/{uid}", json={"role": "superuser"}, headers=ADMIN).status_code == 422
    assert client.patch(f"/api/admin/users/{uid}", json={"role": "agent"}, headers=ADMIN).json()["role"] == "agent"
    assert client.get("/api/agent/conversations", headers=other).status_code == 200  # promotion took effect
    assert make_agent  # (helper exercised in other modules)
