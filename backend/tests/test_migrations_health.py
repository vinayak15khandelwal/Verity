from sqlalchemy import create_engine, inspect

from app.container import run_migrations
from app.db import Base


def test_alembic_migration_matches_orm_models(tmp_path):
    url = f"sqlite:///{tmp_path / 'm.db'}"
    run_migrations(url)
    insp = inspect(create_engine(url))
    assert set(insp.get_table_names()) >= set(Base.metadata.tables) | {"alembic_version"}
    for table, meta in Base.metadata.tables.items():
        assert {c["name"] for c in insp.get_columns(table)} == {c.name for c in meta.columns}, table


def test_health_reports_state(loaded):
    h = loaded.get("/api/health").json()
    assert h["status"] == "ok" and h["documents_ready"] == 2 and h["vector_count"] >= 2
    assert h["embedding_model"] == "hash-bow-384"
