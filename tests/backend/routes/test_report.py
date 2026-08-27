"""Tests for GET /api/report (BUILD_PLAN task 7.2)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from connectors.plate_reader.parser import parse_plate_reader_csv
from connectors.qpcr.parser import parse_qpcr_csv
from pipeline.config import Settings
from pipeline.load import load_parse_result
from scripts.generate_sample_data import generate

client = TestClient(app)


@pytest.mark.integration
def test_get_report_matches_generated_sample_data(
    clean_db: psycopg.Connection[Any], tmp_path: Path
) -> None:
    generate(tmp_path)
    settings = Settings(processed_data_dir=tmp_path / "processed")
    load_parse_result(
        clean_db,
        "plate_reader",
        parse_plate_reader_csv(tmp_path / "plate_reader" / "plate_reader_run1.csv"),
        settings=settings,
    )
    load_parse_result(
        clean_db, "qpcr", parse_qpcr_csv(tmp_path / "qpcr" / "qpcr_run1.csv"), settings=settings
    )

    response = client.get("/api/report")

    assert response.status_code == 200
    body = response.json()
    stats_by_connector = {s["connector"]: s for s in body["stats"]}
    assert stats_by_connector["plate_reader"]["records"] == 9
    assert stats_by_connector["plate_reader"]["dead_letters"] == 3
    assert stats_by_connector["qpcr"]["records"] == 14
    assert stats_by_connector["qpcr"]["null_numeric_count"] == 2
    assert body["run_summary"]["plate_reader"] == {"success": 1}
    assert body["join"]["matched"] == 14
    assert body["join"]["unmatched_plate_reader"] == 2
    assert body["join"]["unmatched_qpcr"] == 2


@pytest.mark.integration
def test_get_report_on_empty_database_does_not_crash(clean_db: psycopg.Connection[Any]) -> None:
    response = client.get("/api/report")

    assert response.status_code == 200
    body = response.json()
    assert body["join"]["matched"] == 0
    assert all(s["records"] == 0 for s in body["stats"])
