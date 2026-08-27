"""Tests for GET /api/dead-letters (BUILD_PLAN task 7.2)."""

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


def _load_one_bad_row_per_connector(
    conn: psycopg.Connection[Any], tmp_path: Path, settings: Settings
) -> None:
    plate_csv = tmp_path / "plate.csv"
    plate_csv.write_text(
        "well_id,absorbance,wavelength,timestamp\nA1,bad,450,2026-01-15T00:00:00\n"
    )
    qpcr_csv = tmp_path / "qpcr.csv"
    qpcr_csv.write_text("sample_id,ct,target\nS1,bad,GAPDH\n")
    load_parse_result(conn, "plate_reader", parse_plate_reader_csv(plate_csv), settings=settings)
    load_parse_result(conn, "qpcr", parse_qpcr_csv(qpcr_csv), settings=settings)


@pytest.mark.integration
def test_list_dead_letters_returns_all_connectors_by_default(
    clean_db: psycopg.Connection[Any], tmp_path: Path
) -> None:
    settings = Settings(processed_data_dir=tmp_path / "processed")
    _load_one_bad_row_per_connector(clean_db, tmp_path, settings)

    response = client.get("/api/dead-letters")

    assert response.status_code == 200
    body = response.json()
    assert {row["connector"] for row in body} == {"plate_reader", "qpcr"}


@pytest.mark.integration
def test_list_dead_letters_filters_by_connector(
    clean_db: psycopg.Connection[Any], tmp_path: Path
) -> None:
    settings = Settings(processed_data_dir=tmp_path / "processed")
    _load_one_bad_row_per_connector(clean_db, tmp_path, settings)

    response = client.get("/api/dead-letters?connector=qpcr")

    assert response.status_code == 200
    body = response.json()
    assert len(body) == 1
    assert body[0]["connector"] == "qpcr"
    assert "non-numeric ct" in body[0]["reason"]
