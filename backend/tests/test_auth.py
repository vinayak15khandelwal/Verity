import time

import jwt
from fastapi.testclient import TestClient

from app.main import create_app
from app.models import User
from app.rag.embeddings import HashEmbedder
from app.security import create_access_token
from tests.conftest import (ADMIN, ADMIN_EMAIL, ADMIN_PASSWORD, REFUND_Q, FakeLLM, bearer, login_token, make_agent,
                            other_user, register)


def test_register_returns_token_and_normalizes_email(anon):
    r = anon.post("/api/auth/register", json={"email": "  New.User@Example.COM ", "password": "long-enough-1"})
    body = r.json()
    assert r.status_code == 201 and body["user"]["email"] == "new.user@example.com" and body["user"]["role"] == "user"
    assert "password" not in str(body) and anon.get("/api/auth/me", headers=bearer(body["access_token"])).status_code == 200


def test_register_validation_and_duplicates(anon):
    assert anon.post("/api/auth/register", json={"email": "not-an-email", "password": "long-enough-1"}).status_code == 422
    assert anon.post("/api/auth/register", json={"email": "a@b.co", "password": "short"}).status_code == 422
    assert anon.post("/api/auth/register", json={"email": "dup@example.com", "password": "long-enough-1"}).status_code == 201
    dup = anon.post("/api/auth/register", json={"email": "DUP@example.com", "password": "long-enough-1"})
    assert dup.status_code == 409 and dup.json()["error"]["code"] == "conflict"


def test_cannot_self_register_as_admin(anon):
    r = anon.post("/api/auth/register", json={"email": "sneaky@example.com", "password": "long-enough-1", "role": "admin"})
    assert r.status_code == 201 and r.json()["user"]["role"] == "user"


def test_passwords_are_stored_as_argon2_hashes(client):
    with client.app.state.container.session_factory() as db:
        for u in db.query(User).all():
            assert u.password_hash.startswith("$argon2") and "pass" not in u.password_hash


def test_login_success_and_uniform_failure_message(anon):
    ok = anon.post("/api/auth/login", json={"email": ADMIN_EMAIL.upper(), "password": ADMIN_PASSWORD})
    assert ok.status_code == 200 and ok.json()["user"]["role"] == "admin"
    wrong_pw = anon.post("/api/auth/login", json={"email": ADMIN_EMAIL, "password": "nope-nope-nope"})
    unknown = anon.post("/api/auth/login", json={"email": "ghost@example.com", "password": "nope-nope-nope"})
    assert wrong_pw.status_code == unknown.status_code == 401
    assert wrong_pw.json() == unknown.json(), "must not reveal whether an email has an account"


def test_missing_garbage_expired_and_forged_tokens_are_rejected(client, anon):
    secret = client.app.state.container.jwt_secret
    user_id = anon.get("/api/auth/me", headers=ADMIN).json()["id"]
    assert anon.get("/api/auth/me").status_code == 401
    assert anon.get("/api/auth/me", headers=bearer("garbage")).status_code == 401
    assert anon.get("/api/auth/me", headers=bearer(create_access_token(user_id, secret, -1))).status_code == 401
    assert anon.get("/api/auth/me", headers=bearer(create_access_token(user_id, "wrong-secret-" + "y" * 32, 60))).status_code == 401
    none_alg = jwt.encode({"sub": user_id, "exp": int(time.time()) + 600}, key="", algorithm="none")
    assert anon.get("/api/auth/me", headers=bearer(none_alg)).status_code == 401, "alg=none tokens must be refused"
    assert anon.get("/api/auth/me", headers=bearer(create_access_token(user_id, secret, 60))).status_code == 200


def test_role_changes_and_deactivation_apply_immediately_to_existing_tokens(client, anon):
    agent = make_agent(client)
    assert anon.get("/api/agent/conversations", headers=agent).status_code == 200
    uid = anon.get("/api/auth/me", headers=agent).json()["id"]
    client.patch(f"/api/admin/users/{uid}", json={"role": "user"}, headers=ADMIN)
    assert anon.get("/api/agent/conversations", headers=agent).status_code == 403  # same token, new role
    client.patch(f"/api/admin/users/{uid}", json={"is_active": False}, headers=ADMIN)
    assert anon.get("/api/auth/me", headers=agent).status_code == 401
    assert anon.post("/api/auth/login", json={"email": "agent@example.com", "password": "password-123"}).status_code == 401


def test_registration_can_be_disabled(settings):
    s = settings.model_copy(update={"allow_registration": False})
    with TestClient(create_app(s, embedder=HashEmbedder(), llm=FakeLLM())) as c:
        assert c.post("/api/auth/register", json={"email": "a@b.co", "password": "long-enough-1"}).status_code == 403


def test_bootstrap_admin_never_overwrites_an_existing_account(settings):
    with TestClient(create_app(settings, embedder=HashEmbedder(), llm=FakeLLM())):
        pass
    changed = settings.model_copy(update={"bootstrap_admin_password": "a-different-password-9"})
    with TestClient(create_app(changed, embedder=HashEmbedder(), llm=FakeLLM())) as c:  # restart, same DB
        assert c.post("/api/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD}).status_code == 200
        assert c.post("/api/auth/login", json={"email": ADMIN_EMAIL, "password": "a-different-password-9"}).status_code == 401


def test_role_matrix(client, anon):
    agent = make_agent(client)
    paths = [("get", "/api/documents"), ("get", "/api/admin/stats"), ("get", "/api/admin/users"),
             ("get", "/api/agent/conversations"), ("get", "/api/conversations"), ("post", "/api/chat")]
    expected = {  # who may call what: (anonymous, user, agent, admin) -> status
        "/api/documents": (401, 403, 403, 200), "/api/admin/stats": (401, 403, 403, 200),
        "/api/admin/users": (401, 403, 403, 200), "/api/agent/conversations": (401, 403, 200, 200),
        "/api/conversations": (401, 200, 200, 200), "/api/chat": (401, 422, 422, 422)}  # 422 = authorized, empty body
    for method, path in paths:
        got = []
        for who in (None, {}, agent, ADMIN):  # {} -> the client's own (ordinary user) token
            client_ = anon if who is None else client
            r = client_.request(method, path, headers=who or None, json={} if method == "post" else None)
            got.append(r.status_code)
        assert tuple(got) == expected[path], (path, got)


def test_users_cannot_see_or_touch_each_others_conversations(loaded):
    mine = loaded.post("/api/chat", json={"message": REFUND_Q}).json()
    cid = mine["conversation_id"]
    intruder = other_user(loaded)
    assert loaded.get("/api/conversations", headers=intruder).json() == []
    assert loaded.get(f"/api/conversations/{cid}", headers=intruder).status_code == 404
    assert loaded.delete(f"/api/conversations/{cid}", headers=intruder).status_code == 404
    assert loaded.post("/api/chat", json={"message": "hello again", "conversation_id": cid}, headers=intruder).status_code == 404
    assert loaded.post("/api/chat/stream", json={"message": "x y z", "conversation_id": cid}, headers=intruder).status_code == 404
    assert loaded.post(f"/api/conversations/{cid}/escalate", headers=intruder).status_code == 404
    assert loaded.get(f"/api/conversations/{cid}").status_code == 200  # still fine for the owner


def test_admin_cannot_demote_or_deactivate_self(client):
    me = client.get("/api/auth/me", headers=ADMIN).json()["id"]
    assert client.patch(f"/api/admin/users/{me}", json={"role": "user"}, headers=ADMIN).status_code == 409
    assert client.patch(f"/api/admin/users/{me}", json={"is_active": False}, headers=ADMIN).status_code == 409
    assert client.patch("/api/admin/users/nope", json={"role": "agent"}, headers=ADMIN).status_code == 404
