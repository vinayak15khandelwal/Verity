from tests.conftest import ADMIN, REFUND_DOC
from tests.test_parsing import make_pdf


def upload(client, name, data, headers=ADMIN, ctype="application/octet-stream"):
    return client.post("/api/documents", headers=headers, files={"file": (name, data, ctype)})


def test_document_endpoints_require_the_admin_role(client, anon):
    assert upload(anon, "a.txt", b"hello world text", headers={}).status_code == 401
    assert anon.get("/api/documents").status_code == 401
    # an ordinary signed-in user is authenticated but not authorized
    assert upload(client, "a.txt", b"hello world text", headers={}).status_code == 403
    assert client.get("/api/documents").status_code == 403
    assert client.delete("/api/documents/whatever").status_code == 403
    assert client.post("/api/documents/reindex").status_code == 403
    assert upload(client, "a.txt", b"hello world text").status_code == 202  # admin token via headers=ADMIN


def test_txt_upload_is_processed_and_indexed(client):
    r = upload(client, "refunds.txt", REFUND_DOC.encode())
    assert r.status_code == 202 and r.json()["status"] == "processing"
    doc = client.get(f"/api/documents/{r.json()['id']}", headers=ADMIN).json()
    assert doc["status"] == "ready" and doc["chunk_count"] >= 1 and doc["error"] is None
    assert client.get("/api/health").json()["vector_count"] == doc["chunk_count"]


def test_pdf_upload_records_pages(client):
    data = make_pdf(["Refund policy page one.", "Shipping details page two."])
    r = upload(client, "policy.pdf", data)
    doc = client.get(f"/api/documents/{r.json()['id']}", headers=ADMIN).json()
    assert doc["status"] == "ready" and doc["page_count"] == 2


def test_corrupt_pdf_is_marked_failed_and_service_survives(client):
    r = upload(client, "broken.pdf", b"%PDF-1.7 garbage garbage")
    assert r.status_code == 202
    doc = client.get(f"/api/documents/{r.json()['id']}", headers=ADMIN).json()
    assert doc["status"] == "failed" and "PDF" in doc["error"] and doc["chunk_count"] == 0
    assert client.get("/api/health").json()["vector_count"] == 0
    assert upload(client, "ok.txt", b"A perfectly fine document about widgets.").status_code == 202


def test_validation_errors(client):
    assert upload(client, "a.exe", b"x").status_code == 422
    assert upload(client, "a.txt", b"").status_code == 422
    assert upload(client, "big.txt", b"a" * (1024 * 1024 + 1)).status_code == 413


def test_duplicate_upload_conflicts(client):
    assert upload(client, "a.txt", REFUND_DOC.encode()).status_code == 202
    r = upload(client, "copy.txt", REFUND_DOC.encode())
    assert r.status_code == 409 and r.json()["error"]["code"] == "conflict"


def test_path_traversal_in_filename_is_stripped(client):
    r = upload(client, "../../etc/passwd.txt", b"some harmless text about passwords")
    assert r.json()["filename"] == "passwd.txt"


def test_delete_removes_document_chunks_and_vectors(client):
    doc_id = upload(client, "a.txt", REFUND_DOC.encode()).json()["id"]
    assert client.get("/api/health").json()["vector_count"] > 0
    assert client.delete(f"/api/documents/{doc_id}", headers=ADMIN).status_code == 204
    assert client.get("/api/health").json()["vector_count"] == 0
    assert client.get(f"/api/documents/{doc_id}", headers=ADMIN).status_code == 404
    assert client.delete(f"/api/documents/{doc_id}", headers=ADMIN).status_code == 404


def test_reindex_rebuilds_vectors_from_sqlite(loaded):
    before = loaded.get("/api/health").json()["vector_count"]
    r = loaded.post("/api/documents/reindex", headers=ADMIN)
    assert r.json()["chunks_indexed"] == before == loaded.get("/api/health").json()["vector_count"]
