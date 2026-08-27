"""Tests for GET /api/join (BUILD_PLAN task 7.2)."""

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

client = TestClient(app)


@pytest.mark.integration
def test_get_join_returns_matched_and_unmatched_rows(
    clean_db: psycopg.Connection[Any], tmp_path: Path
) -> None:
    settings = Settings(processed_data_dir=tmp_path / "processed")
    plate_csv = tmp_path / "plate.csv"
    plate_csv.write_text(
        "well_id,absorbance,wavelength,timestamp,run_date\n"
        "A1,0.5,450,2026-01-15T00:00:00,2026-01-15\n"
        "A2,0.6,450,2026-01-15T00:00:00,2026-01-15\n"
    )
    qpcr_csv = tmp_path / "qpcr.csv"
    qpcr_csv.write_text("sample_id,ct,target,well_position,run_date\nS1,22.4,GAPDH,A1,2026-01-15\n")
    load_parse_result(
        clean_db, "plate_reader", parse_plate_reader_csv(plate_csv), settings=settings
    )
    load_parse_result(clean_db, "qpcr", parse_qpcr_csv(qpcr_csv), settings=settings)

    response = client.get("/api/join")

    assert response.status_code == 200
    body = response.json()
    assert body["summary"]["matched"] == 1
    assert body["summary"]["unmatched_plate_reader"] == 1
    assert body["summary"]["unmatched_qpcr"] == 0
    assert len(body["matched"]) == 1
    assert body["matched"][0]["well"] == "A1"
    assert body["matched"][0]["sample_id"] == "S1"
    assert len(body["unmatched_plate_reader"]) == 1
    assert body["unmatched_plate_reader"][0]["well"] == "A2"


@pytest.mark.integration
def test_get_join_on_empty_database_does_not_crash(clean_db: psycopg.Connection[Any]) -> None:
    response = client.get("/api/join")

    assert response.status_code == 200
    body = response.json()
    assert body["summary"]["matched"] == 0
    assert body["matched"] == []
