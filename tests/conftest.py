"""Shared fixtures for integration tests (require live Postgres), available
to every test package under tests/ — pipeline, analysis, and any future one.

Tests using pg_conn are marked `integration` (pyproject.toml registers the
marker) and are excluded from the pre-commit fast subset via
`-m "not integration"`. CI's test job runs the full suite, including these,
against a live Postgres service (see .github/workflows/ci.yml).

Isolation strategy: rather than truncating tables between tests (which
would race with parallel runs and complicate teardown ordering against
foreign keys), each test writes rows tagged with a value unique to that
test invocation (a source_file path via pytest's tmp_path fixture, or for
cross-instrument join tests, a unique run_date) and queries only rows
matching its own tag. Tests never need to see or clean up another test's
rows.

`clean_db` is the deliberate exception: tests that aggregate over entire
tables by design (the data-quality report, and now the dashboard API's
report/join endpoints) have no natural per-test tag to scope by, so they
truncate everything first instead. Safe because this only ever runs
against a dev/test Postgres, never production data.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import psycopg
import pytest

from pipeline.config import Settings
from pipeline.db import apply_migrations, get_connection

_ALL_TABLES = (
    "plate_reader_records",
    "hplc_records",
    "flow_cytometry_records",
    "qpcr_records",
    "dead_letters",
    "ingestion_runs",
)


@pytest.fixture
def pg_conn() -> Iterator[psycopg.Connection[Any]]:
    """A live Postgres connection with migrations applied."""
    conn = get_connection(Settings())
    apply_migrations(conn)
    try:
        yield conn
    finally:
        conn.close()


@pytest.fixture
def clean_db(pg_conn: psycopg.Connection[Any]) -> psycopg.Connection[Any]:
    """`pg_conn`, but with every data table truncated first — for tests
    that need exact, deterministic counts over the whole table rather than
    scoping by a unique tag."""
    with pg_conn.cursor() as cur:
        cur.execute(f"TRUNCATE {', '.join(_ALL_TABLES)}")
    pg_conn.commit()
    return pg_conn
