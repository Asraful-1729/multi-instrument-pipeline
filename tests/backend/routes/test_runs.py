"""Tests for GET /api/ingestion-runs (BUILD_PLAN task 7.2)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from connectors.plate_reader.parser import parse_plate_reader_csv
from pipeline.config import Settings
from pipeline.load import load_parse_result

client = TestClient(app)


@pytest.mark.integration
def test_list_ingestion_runs_returns_loaded_runs(
    clean_db: psycopg.Connection[Any], tmp_path: Path
) -> None:
    csv_path = tmp_path / "plate.csv"
    csv_path.write_text("well_id,absorbance,wavelength,timestamp\nA1,0.5,450,2026-01-15T00:00:00\n")
    settings = Settings(processed_data_dir=tmp_path / "processed")
    summary = load_parse_result(
        clean_db, "plate_reader", parse_plate_reader_csv(csv_path), settings=settings
    )

    response = client.get("/api/ingestion-runs")

    assert response.status_code == 200
    body = response.json()
    assert len(body) == 1
    assert body[0]["run_id"] == str(summary.run_id)
    assert body[0]["connector"] == "plate_reader"
    assert body[0]["status"] == "success"
    assert body[0]["records_loaded"] == 1


@pytest.mark.integration
def test_list_ingestion_runs_respects_limit(
    clean_db: psycopg.Connection[Any], tmp_path: Path
) -> None:
    settings = Settings(processed_data_dir=tmp_path / "processed")
    for i in range(3):
        csv_path = tmp_path / f"plate{i}.csv"
        csv_path.write_text(
            "well_id,absorbance,wavelength,timestamp\nA1,0.5,450,2026-01-15T00:00:00\n"
        )
        load_parse_result(
            clean_db, "plate_reader", parse_plate_reader_csv(csv_path), settings=settings
        )

    response = client.get("/api/ingestion-runs?limit=2")

    assert response.status_code == 200
    assert len(response.json()) == 2
