"""Postgres connection management and schema migrations (BUILD_PLAN task 3.1).

Migration files live in db/migrations/ as plain numbered .sql files (see
docs/adr/0002-migration-tooling.md for why this is plain SQL, not Alembic).
Applied migrations are recorded in a schema_migrations table so a file is
never re-applied.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Final

import psycopg
import structlog

from pipeline.config import Settings

logger = structlog.get_logger(__name__)

REPO_ROOT = Path(__file__).resolve().parent.parent
MIGRATIONS_DIR = REPO_ROOT / "db" / "migrations"

# Every table db/migrations/0001_init.sql creates. Single source of truth
# for "all the data this pipeline has ever loaded" — used by test fixtures
# that need a full reset (tests/conftest.py's clean_db) and by the
# dashboard API's destructive reset action (backend/routes/actions.py),
# so the table list only has to change in one place if the schema grows.
ALL_DATA_TABLES: Final[tuple[str, ...]] = (
    "plate_reader_records",
    "hplc_records",
    "flow_cytometry_records",
    "qpcr_records",
    "dead_letters",
    "ingestion_runs",
)


def get_connection(settings: Settings | None = None) -> psycopg.Connection[Any]:
    """Open a new connection using DATABASE_URL from *settings*, or from
    the environment/.env if settings is not provided."""
    settings = settings or Settings()
    return psycopg.connect(settings.database_url)


def _ensure_migrations_table(conn: psycopg.Connection[Any]) -> None:
    with conn.cursor() as cur:
        cur.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            "filename TEXT PRIMARY KEY, "
            "applied_at TIMESTAMPTZ NOT NULL DEFAULT now())"
        )
    conn.commit()


def _applied_migrations(conn: psycopg.Connection[Any]) -> set[str]:
    with conn.cursor() as cur:
        cur.execute("SELECT filename FROM schema_migrations")
        return {row[0] for row in cur.fetchall()}


def apply_migrations(
    conn: psycopg.Connection[Any], migrations_dir: Path = MIGRATIONS_DIR
) -> list[str]:
    """Apply every .sql file in migrations_dir not yet recorded as applied,
    in filename order, each in its own transaction.

    Returns the filenames applied by this call (empty if the schema was
    already up to date). Safe to call repeatedly: already-applied files are
    skipped, never re-run.
    """
    _ensure_migrations_table(conn)
    already_applied = _applied_migrations(conn)

    newly_applied: list[str] = []
    for path in sorted(migrations_dir.glob("*.sql")):
        if path.name in already_applied:
            continue
        sql = path.read_text(encoding="utf-8")
        with conn.cursor() as cur:
            cur.execute(sql)
            cur.execute("INSERT INTO schema_migrations (filename) VALUES (%s)", (path.name,))
        conn.commit()
        newly_applied.append(path.name)
        logger.info("migration_applied", filename=path.name)

    return newly_applied
