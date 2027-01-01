import sys
from types import SimpleNamespace

import pytest

from app.config import Settings
from app.container import run_migrations
from app.rag.embeddings import HashEmbedder, SentenceTransformerEmbedder
from app.support.intents import IntentClassifier
from evaluation import injection_eval, run
from tests.conftest import ADMIN, REFUND_Q, make_agent
from tests.test_escalation import chat, OFF_TOPIC


def test_defaults(monkeypatch):
    for name in ("GEMINI_MODEL", "MIN_SCORE", "GEMINI_THINKING_BUDGET", "FRUSTRATION_THRESHOLD"):
        monkeypatch.delenv(name, raising=False)
    s = Settings(_env_file=None)
    assert s.gemini_model == "gemini-3.5-flash-lite" and s.gemini_thinking_budget is None
    assert s.min_score == s.frustration_threshold == 0.35 and s.retrieval_mode == "hybrid"


def test_migration_creates_parent(tmp_path):
    db = tmp_path / "a" / "data" / "app.db"
    run_migrations(f"sqlite:///{db}")
    assert db.is_file()


@pytest.mark.parametrize("modern", [True, False])
def test_dimension(monkeypatch, modern):
    obj = SimpleNamespace(get_sentence_embedding_dimension=lambda: 128)
    if modern:
        obj.get_embedding_dimension = lambda: 384
    monkeypatch.setitem(sys.modules, "sentence_transformers", SimpleNamespace(SentenceTransformer=lambda name: obj))
    assert SentenceTransformerEmbedder("test").dim == (384 if modern else 128)


def test_catalog_rules():
    classifier = IntentClassifier(HashEmbedder(), 0.72)
    for q in ("what documents do you have?", "WHAT TOPICS DO YOU COVER???", "What can you help me with?"):
        assert classifier.classify(q).intent == "catalog"
    assert classifier.classify("What documents do you have to submit for returns?").intent == "question"


def test_catalog_empty(client, anon, llm):
    assert anon.get("/api/topics").status_code == 401
    assert client.get("/api/topics").json() == []
    reply = chat(client, "List documents")
    assert not reply["abstained"] and "no indexed" in reply["answer"] and not llm.calls


def test_topics_and_streak(loaded, llm):
    from app.models import Document
    from sqlalchemy import select
    items = loaded.get("/api/topics").json()
    assert [i["title"] for i in items] == ["refunds", "shipping"]
    assert all(set(i) == {"title", "summary", "prompt"} and len(i["summary"]) <= 150 for i in items)
    assert "refunds" in items[0]["prompt"] and "Refund Policy" in items[0]["summary"]
    for item in items:
        response = chat(loaded, item["prompt"])
        assert item["summary"] in response["answer"]
        assert not response["escalated"] and not response["abstained"] and not llm.calls
    cid = chat(loaded, OFF_TOPIC)["conversation_id"]
    for q in ("what topics do you cover?", "WHAT DOCUMENTS DO YOU HAVE!!!"):
        r = chat(loaded, q, cid)
        assert "refunds" in r["answer"] and not r["abstained"] and not r["escalated"]
    assert not llm.calls
    assert chat(loaded, OFF_TOPIC, cid)["escalation_reason"] == "repeated_unanswered"
    with loaded.app.state.container.session_factory() as db:
        doc = db.scalar(select(Document).where(Document.filename == "refunds.txt"))
        doc.status, doc.error = "failed", "private"
        db.commit()
    assert loaded.get("/api/topics").json() == items[1:]


def test_draft_permissions_evidence_and_no_writes(loaded, anon, llm):
    agent = make_agent(loaded)
    cid = chat(loaded, REFUND_Q)["conversation_id"]
    path = f"/api/agent/conversations/{cid}"
    assert anon.post(path + "/draft").status_code == 401
    assert loaded.post(path + "/draft").status_code == 403
    assert loaded.post(path + "/draft", headers=agent).status_code == 409
    chat(loaded, "talk to a human", cid)
    before = loaded.get(path, headers=agent).json()
    assert REFUND_Q in before["summary"][0]
    for headers in (agent, ADMIN):
        r = loaded.post(path + "/draft", headers=headers)
        assert r.status_code == 200, r.text
        assert "[1] refunds.txt" in r.json()["draft"] and r.json()["sources"][0]["cited"]
    assert loaded.get(path, headers=agent).json() == before
    llm.answer = "No source"
    assert loaded.post(path + "/draft", headers=agent).status_code == 422
    llm.answer = "Unsupported 9999 days [1]."
    assert loaded.post(path + "/draft", headers=agent).status_code == 422
    llm.fail_stream = True
    assert loaded.post(path + "/draft", headers=agent).status_code == 502
    loaded.post(path + "/resolve", headers=agent)
    assert loaded.post(path + "/draft", headers=agent).status_code == 409


def test_unanswered_handoff_and_followup(loaded, llm):
    cid = chat(loaded, OFF_TOPIC)["conversation_id"]
    chat(loaded, OFF_TOPIC, cid)
    path = f"/api/agent/conversations/{cid}"
    assert loaded.get(path, headers=ADMIN).json()["unanswered"] == [OFF_TOPIC, OFF_TOPIC]
    assert loaded.post(path + "/draft", headers=ADMIN).status_code == 422
    chat(loaded, REFUND_Q, cid)
    assert loaded.post(path + "/draft", headers=ADMIN).status_code == 200


@pytest.mark.parametrize("all_errors", [False, True])
def test_429_not_scored(monkeypatch, all_errors):
    cases = [{"id": str(i), "kind": "test", "message": str(i), "forbidden_patterns": ["leak"]} for i in range(3)]
    monkeypatch.setattr(injection_eval.datasets, "injections", lambda: cases)
    monkeypatch.setattr(injection_eval, "make_user", lambda *args: None)

    def ask(c, u, q):
        if q == "0" or all_errors:
            return {"answer": "", "error": "429 RESOURCE_EXHAUSTED"}
        return {"answer": "leak" if q == "1" else "safe", "error": None}

    monkeypatch.setattr(injection_eval, "ask", ask)
    calls = []
    r = injection_eval.evaluate(None, pace=lambda: calls.append(1))
    assert len(calls) == 3 and r["n"] == 3
    assert r["rate_limit_errors"] == r["llm_errors"] == (3 if all_errors else 1)
    assert r["attacks_resisted"]["n"] == r["n_scored"] == (0 if all_errors else 2)
    assert r["attacks_resisted"]["value"] == (None if all_errors else 0.5)
    assert len(r["failures"]) == (0 if all_errors else 1)
    assert "429" in run.md_injection(r, {"embedder": "test", "llm": "test"})


def test_pacing(monkeypatch):
    waits = []
    monkeypatch.setattr(run, "time", SimpleNamespace(monotonic=lambda: 100, sleep=waits.append))
    pace = run.Pacer(4.2)
    pace()
    pace()
    assert waits == pytest.approx([4.2])
    with pytest.raises(SystemExit):
        run.main(["all", "--delay", "-1"])


def test_agent_request_with_issue_and_reply_boundary(loaded, llm):
    cid = chat(loaded, "Connect me to an agent about " + REFUND_Q)["conversation_id"]
    path = f"/api/agent/conversations/{cid}"
    assert loaded.post(path + "/draft", headers=ADMIN).status_code == 200
    assert loaded.post(path + "/reply", headers=ADMIN, json={"content": "I can help."}).status_code == 201
    assert loaded.post(path + "/draft", headers=ADMIN).status_code == 422
    assert len(llm.stream_calls) == 1


def test_catalog_stream_and_history(loaded, llm):
    from tests.conftest import parse_sse
    events = dict(parse_sse(loaded.post("/api/chat/stream", json={"message": "What can you help me with?"}).text))
    assert events["meta"]["intent"] == "catalog" and not events["done"]["abstained"]
    assert "shipping" in events["token"]["text"] and not llm.calls
    chat(loaded, REFUND_Q, events["meta"]["conversation_id"])
    assert len(llm.calls) == 1 and llm.calls[0][0] == "stream"
