"""Tests for POST /api/actions/{migrate,generate-sample-data,run,reset}
(BUILD_PLAN task 7.3)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from connectors.plate_reader.parser import parse_plate_reader_csv
from pipeline.config import Settings
from pipeline.db import ALL_DATA_TABLES
from pipeline.load import load_parse_result
from scripts.generate_sample_data import generate

client = TestClient(app)


@pytest.mark.integration
def test_migrate_action_is_idempotent(clean_db: psycopg.Connection[Any]) -> None:
    """clean_db's pg_conn fixture already applied migrations — calling the
    action again must return an empty `applied` list, not re-run or error
    (the underlying behavior is already proven in tests/pipeline/test_db.py;
    this just proves the route calls it and returns the right shape)."""
    response = client.post("/api/actions/migrate")

    assert response.status_code == 200
    assert response.json() == {"applied": []}


@pytest.mark.integration
def test_generate_sample_data_action_writes_the_expected_files(
    clean_db: psycopg.Connection[Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RAW_DATA_DIR", str(tmp_path))

    response = client.post("/api/actions/generate-sample-data")

    assert response.status_code == 200
    written = response.json()["written"]
    assert len(written) == 4
    for path_str in written:
        assert Path(path_str).exists()


@pytest.mark.integration
def test_run_action_executes_the_full_pipeline_dag(
    clean_db: psycopg.Connection[Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # All four connectors need real data, not just one: an empty connector
    # directory fails its freshness check, which retries with real sleeps
    # (slow) and makes the DAG's overall `succeeded` False, not True —
    # `generate_sample_data` populates every connector at once, avoiding
    # both problems (this was a genuine bug in an earlier version of this
    # test, caught by actually running it rather than assuming it'd pass).
    raw_dir = tmp_path / "raw"
    generate(raw_dir)
    monkeypatch.setenv("RAW_DATA_DIR", str(raw_dir))
    monkeypatch.setenv("PROCESSED_DATA_DIR", str(tmp_path / "processed"))
    monkeypatch.setenv("DATA_FRESHNESS_SLA_HOURS", "1000000")

    response = client.post("/api/actions/run")

    assert response.status_code == 200
    body = response.json()
    assert body["succeeded"] is True
    task_ids = {t["task_id"] for t in body["task_results"]}
    assert "ingest_plate_reader" in task_ids
    assert "cross_instrument_join" in task_ids


@pytest.mark.integration
def test_reset_action_truncates_every_table(
    clean_db: psycopg.Connection[Any], tmp_path: Path
) -> None:
    csv_path = tmp_path / "plate.csv"
    csv_path.write_text("well_id,absorbance,wavelength,timestamp\nA1,0.5,450,2026-01-15T00:00:00\n")
    settings = Settings(processed_data_dir=tmp_path / "processed")
    load_parse_result(clean_db, "plate_reader", parse_plate_reader_csv(csv_path), settings=settings)

    with clean_db.cursor() as cur:
        cur.execute("SELECT count(*) FROM plate_reader_records")
        assert cur.fetchone() == (1,)
    # Commit to close this SELECT's transaction: the reset action truncates
    # via a separate connection (get_db()), and an uncommitted read here
    # would leave clean_db "idle in transaction", deadlocking that TRUNCATE.
    clean_db.commit()

    response = client.post("/api/actions/reset")

    assert response.status_code == 200
    assert set(response.json()["tables_truncated"]) == set(ALL_DATA_TABLES)

    with clean_db.cursor() as cur:
        for table in ALL_DATA_TABLES:
            cur.execute(f"SELECT count(*) FROM {table}")
            assert cur.fetchone() == (0,), f"{table} was not truncated"
