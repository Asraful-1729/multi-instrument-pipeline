"""Tests for pipeline.db: migrations create the expected schema and are
idempotent (BUILD_PLAN task 3.1)."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

import psycopg
import pytest

from pipeline.db import apply_migrations

EXPECTED_TABLES = frozenset(
    {
        "schema_migrations",
        "ingestion_runs",
        "dead_letters",
        "plate_reader_records",
        "hplc_records",
        "flow_cytometry_records",
        "qpcr_records",
    }
)


@pytest.mark.integration
def test_migrations_create_expected_tables(pg_conn: psycopg.Connection[Any]) -> None:
    with pg_conn.cursor() as cur:
        cur.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
        )
        tables = {row[0] for row in cur.fetchall()}
    assert EXPECTED_TABLES.issubset(tables)


@pytest.mark.integration
def test_apply_migrations_is_idempotent(pg_conn: psycopg.Connection[Any]) -> None:
    # pg_conn fixture already applied migrations once; calling again must
    # be a no-op, not a re-run or an error (e.g. "table already exists").
    applied_again = apply_migrations(pg_conn)
    assert applied_again == []


@pytest.mark.integration
def test_apply_migrations_applies_and_records_a_new_file(
    pg_conn: psycopg.Connection[Any], tmp_path: Path
) -> None:
    """Exercises the actual apply path (not just the already-applied
    no-op): a never-before-seen migration file gets executed and recorded,
    and a second call against the same directory then no-ops on it."""
    migrations_dir = tmp_path / "migrations"
    migrations_dir.mkdir()
    unique_name = f"9999_{uuid.uuid4().hex}_throwaway.sql"
    (migrations_dir / unique_name).write_text("SELECT 1;")

    applied = apply_migrations(pg_conn, migrations_dir)
    assert applied == [unique_name]

    applied_again = apply_migrations(pg_conn, migrations_dir)
    assert applied_again == []


@pytest.mark.integration
def test_records_table_rejects_duplicate_source_file_row_hash(
    pg_conn: psycopg.Connection[Any],
) -> None:
    """The UNIQUE (source_file, row_hash) constraint that idempotent
    loading (task 3.3) depends on actually exists at the DB level."""
    with pg_conn.cursor() as cur:
        cur.execute(
            "INSERT INTO ingestion_runs "
            "(run_id, connector, source_file, started_at, status) "
            "VALUES (gen_random_uuid(), 'plate_reader', 'unique-constraint-test.csv', "
            "now(), 'success') RETURNING run_id"
        )
        run_id = cur.fetchone()
        assert run_id is not None

        insert_sql = (
            "INSERT INTO plate_reader_records "
            "(run_id, row_hash, instrument, run_date, operator, method, well_id, "
            'absorbance, wavelength, "timestamp", source_file, transform_version, '
            "ingested_at) "
            "VALUES (%s, 'dup-hash', 'plate_reader', '2026-08-23', 'unknown', 'unknown', "
            "'A1', 0.1, 450.0, '2026-08-23T00:00:00', 'unique-constraint-test.csv', '1', now())"
        )
        cur.execute(insert_sql, (run_id[0],))

        with pytest.raises(psycopg.errors.UniqueViolation):
            cur.execute(insert_sql, (run_id[0],))
    pg_conn.rollback()
