"""Alembic environment. The DB URL comes from app settings unless a caller (the app's
startup hook, or a test) has already set `sqlalchemy.url` programmatically."""
from pathlib import Path

from alembic import context
from sqlalchemy.engine import make_url
from sqlalchemy import engine_from_config, pool

from app import models  # noqa: F401  (registers tables on Base.metadata)
from app.config import get_settings
from app.db import Base

config = context.config
target_metadata = Base.metadata

_PLACEHOLDER = "driver://user:pass@localhost/dbname"


def _url() -> str:
    url = config.get_main_option("sqlalchemy.url")
    return get_settings().database_url if not url or url == _PLACEHOLDER else url


def run_migrations_offline() -> None:
    context.configure(url=_url(), target_metadata=target_metadata, literal_binds=True,
                      dialect_opts={"paramstyle": "named"}, render_as_batch=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    section = config.get_section(config.config_ini_section, {})
    section["sqlalchemy.url"] = _url()
    url = make_url(section["sqlalchemy.url"])
    if url.get_backend_name() == "sqlite" and url.database and url.database != ":memory:" and not url.database.startswith("file:"):
        Path(url.database).parent.mkdir(parents=True, exist_ok=True)
    connectable = engine_from_config(section, prefix="sqlalchemy.", poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata,
                          render_as_batch=True)  # batch mode: SQLite-friendly ALTERs
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
