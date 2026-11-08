from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.main import create_app
from app.models import AnswerCache
from app.rag.embeddings import HashEmbedder
from tests.conftest import ADMIN, REFUND_Q, SHIPPING_DOC, FakeLLM, other_user


def chat(client, message, cid=None, headers=None):
    return client.post("/api/chat", json={"message": message, "conversation_id": cid}, headers=headers).json()


def test_repeat_first_question_is_served_from_cache_without_calling_the_llm(loaded, llm):
    first = chat(loaded, REFUND_Q)
    assert not first["cached"] and len(llm.stream_calls) == 1
    second = chat(loaded, REFUND_Q, headers=other_user(loaded))  # a different customer, a new conversation
    assert second["cached"] is True and len(llm.stream_calls) == 1, "LLM must not be called on a cache hit"
    assert second["answer"] == first["answer"] and second["cited"] == first["cited"]
    assert second["sources"] == first["sources"] and second["conversation_id"] != first["conversation_id"]
    s = loaded.get("/api/admin/stats", headers=ADMIN).json()
    assert s["answers"]["cached"] == 1 and s["answers"]["cache_hit_rate"] == 0.5 and s["totals"]["cache_entries"] == 1


def test_cache_key_normalizes_case_spacing_and_trailing_punctuation(loaded, llm):
    chat(loaded, REFUND_Q)
    variant = "  " + REFUND_Q.upper().replace(" ", "  ").rstrip("?") + "??  "
    assert chat(loaded, variant)["cached"] is True and len(llm.stream_calls) == 1


def test_streaming_a_cache_hit_still_follows_the_event_protocol(loaded):
    from tests.conftest import parse_sse
    chat(loaded, REFUND_Q)
    kinds = [k for k, _ in parse_sse(loaded.post("/api/chat/stream", json={"message": REFUND_Q}).text)]
    assert kinds == ["meta", "token", "sources", "done"]


def test_uploading_or_deleting_a_document_invalidates_the_cache(loaded, llm):
    chat(loaded, REFUND_Q)
    new = loaded.post("/api/documents", headers=ADMIN, files={"file": ("extra.txt", b"Gift wrapping costs 4 dollars per item.", "text/plain")})
    assert chat(loaded, REFUND_Q)["cached"] is False and len(llm.stream_calls) == 2, "knowledge base changed -> miss"
    assert chat(loaded, REFUND_Q)["cached"] is True
    loaded.delete(f"/api/documents/{new.json()['id']}", headers=ADMIN)
    # back to the earlier document set: that earlier cached answer is valid again, which is correct
    assert chat(loaded, REFUND_Q)["cached"] is True
    docs = loaded.get("/api/documents", headers=ADMIN).json()
    refunds = next(d for d in docs if d["filename"] == "refunds.txt")
    loaded.delete(f"/api/documents/{refunds['id']}", headers=ADMIN)
    assert chat(loaded, REFUND_Q)["cached"] is False, "the document behind the answer is gone -> must not serve it"


def test_follow_ups_and_abstentions_are_never_cached(loaded, llm):
    a = chat(loaded, REFUND_Q)
    chat(loaded, REFUND_Q, a["conversation_id"])  # has history -> not cached, calls the LLM again
    assert len(llm.stream_calls) == 2
    chat(loaded, "Volcano tourism itineraries in Iceland")
    assert chat(loaded, "Volcano tourism itineraries in Iceland")["cached"] is False
    llm.answer = "I couldn't find that in the available documents."
    chat(loaded, "How many days do express shipping orders take within the United States?")
    assert loaded.get("/api/admin/stats", headers=ADMIN).json()["totals"]["cache_entries"] == 1


def test_entries_expire_after_the_ttl(loaded, llm):
    chat(loaded, REFUND_Q)
    with loaded.app.state.container.session_factory() as db:
        row = db.query(AnswerCache).one()
        row.created_at = datetime.now(timezone.utc) - timedelta(hours=25)
        db.commit()
    assert chat(loaded, REFUND_Q)["cached"] is False and len(llm.stream_calls) == 2


def test_cache_can_be_disabled_and_config_changes_change_the_key(settings):
    off = settings.model_copy(update={"cache_enabled": False})
    llm = FakeLLM()
    with TestClient(create_app(off, embedder=HashEmbedder(), llm=llm)) as c:
        from tests.conftest import register, bearer
        c.headers.update(bearer(register(c, "u@example.com")["access_token"]))
        admin = bearer(c.post("/api/auth/login", json={"email": "admin@example.com", "password": "admin-pass-123"}).json()["access_token"])
        c.post("/api/documents", headers=admin, files={"file": ("r.txt", SHIPPING_DOC.encode(), "text/plain")})
        q = "How many business days does express shipping take in the United States?"
        chat(c, q), chat(c, q)
        assert len(llm.stream_calls) == 2
    from app.rag.cache import AnswerCache as Service
    assert Service(settings)._config_fp != Service(settings.model_copy(update={"top_k": 9}))._config_fp
    assert Service(settings)._config_fp != Service(settings.model_copy(update={"min_score": 0.5}))._config_fp
