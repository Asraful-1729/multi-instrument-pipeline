"""Shared fixtures for pipeline integration tests (require live Postgres).

Tests using pg_conn are marked `integration` (pyproject.toml registers the
marker) and are excluded from the pre-commit fast subset via
`-m "not integration"`. CI's test job runs the full suite, including these,
against a live Postgres service (see .github/workflows/ci.yml).

Isolation strategy: rather than truncating tables between tests (which
would race with parallel runs and complicate teardown ordering against
foreign keys), each test writes rows tagged with a source_file path unique
to that test invocation (via pytest's tmp_path fixture) and queries only
rows matching its own source_file. Tests never need to see or clean up
another test's rows.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import psycopg
import pytest

from pipeline.config import Settings
from pipeline.db import apply_migrations, get_connection


@pytest.fixture
def pg_conn() -> Iterator[psycopg.Connection[Any]]:
    """A live Postgres connection with migrations applied."""
    conn = get_connection(Settings())
    apply_migrations(conn)
    try:
        yield conn
    finally:
        conn.close()
