"""Tests for the plate-reader CSV parser."""

from __future__ import annotations

from pathlib import Path

import pytest

from connectors.plate_reader.parser import parse_plate_reader_csv


@pytest.fixture()
def happy_path_csv(tmp_path: Path) -> Path:
    content = (
        "well_id,absorbance,wavelength,timestamp,operator,method,instrument,run_date\n"
        "A1,0.523,450.0,2026-08-23T14:30:00,jsmith,ELISA,plate_reader,2026-08-23\n"
        "A2,0.612,450.0,2026-08-23T14:30:05,jsmith,ELISA,plate_reader,2026-08-23\n"
        "B1,0.498,450.0,2026-08-23T14:30:10,jsmith,ELISA,plate_reader,2026-08-23\n"
    )
    p = tmp_path / "plate_reader_happy.csv"
    p.write_text(content)
    return p


@pytest.fixture()
def missing_operator_csv(tmp_path: Path) -> Path:
    content = (
        "well_id,absorbance,wavelength,timestamp,method\n"
        "A1,0.523,450.0,2026-08-23T14:30:00,ELISA\n"
        "A2,0.612,450.0,2026-08-23T14:30:05,ELISA\n"
    )
    p = tmp_path / "plate_reader_no_operator.csv"
    p.write_text(content)
    return p


@pytest.fixture()
def malformed_timestamp_csv(tmp_path: Path) -> Path:
    content = (
        "well_id,absorbance,wavelength,timestamp,operator\n"
        "A1,0.523,450.0,2026-08-23T14:30:00,jsmith\n"
        "A2,not_a_number,450.0,2026-08-23T14:30:05,jsmith\n"
        "B1,0.498,450.0,not-a-timestamp,jsmith\n"
        "B2,0.700,xyz,2026-08-23T14:30:15,jsmith\n"
    )
    p = tmp_path / "plate_reader_malformed.csv"
    p.write_text(content)
    return p


@pytest.fixture()
def empty_csv(tmp_path: Path) -> Path:
    p = tmp_path / "plate_reader_empty.csv"
    p.write_text("")
    return p


@pytest.fixture()
def header_only_csv(tmp_path: Path) -> Path:
    content = "well_id,absorbance,wavelength,timestamp,operator\n"
    p = tmp_path / "plate_reader_header_only.csv"
    p.write_text(content)
    return p


@pytest.fixture()
def duplicate_well_ids_csv(tmp_path: Path) -> Path:
    content = (
        "well_id,absorbance,wavelength,timestamp,operator\n"
        "A1,0.523,450.0,2026-08-23T14:30:00,jsmith\n"
        "A1,0.555,450.0,2026-08-23T14:35:00,jsmith\n"
        "B1,0.498,450.0,2026-08-23T14:30:10,jsmith\n"
    )
    p = tmp_path / "plate_reader_dupes.csv"
    p.write_text(content)
    return p


def test_happy_path(happy_path_csv: Path) -> None:
    result = parse_plate_reader_csv(happy_path_csv)
    assert result.records.height == 3
    assert result.dead_letters == []
    assert result.source_file == str(happy_path_csv)

    row = result.records.row(0, named=True)
    assert row["well_id"] == "A1"
    assert row["absorbance"] == pytest.approx(0.523)
    assert row["wavelength"] == pytest.approx(450.0)
    assert row["timestamp"] == "2026-08-23T14:30:00"
    assert row["operator"] == "jsmith"
    assert row["method"] == "ELISA"
    assert row["instrument"] == "plate_reader"
    assert row["run_date"] == "2026-08-23"
    assert row["source_file"] == str(happy_path_csv)
    assert row["transform_version"] == "1"
    assert row["ingested_at"]


def test_missing_operator_defaults_to_unknown(missing_operator_csv: Path) -> None:
    result = parse_plate_reader_csv(missing_operator_csv)
    assert result.records.height == 2
    assert result.dead_letters == []

    for i in range(result.records.height):
        row = result.records.row(i, named=True)
        assert row["operator"] == "unknown"
        assert row["instrument"] == "plate_reader"
        assert row["run_date"] == "2026-08-23"


def test_malformed_rows_go_to_dead_letter(malformed_timestamp_csv: Path) -> None:
    result = parse_plate_reader_csv(malformed_timestamp_csv)
    assert result.records.height == 1
    assert len(result.dead_letters) == 3

    reasons = [dl.reason for dl in result.dead_letters]
    assert any("non-numeric absorbance" in r for r in reasons)
    assert any("malformed timestamp" in r for r in reasons)
    assert any("non-numeric wavelength" in r for r in reasons)

    valid_row = result.records.row(0, named=True)
    assert valid_row["well_id"] == "A1"


def test_empty_file_yields_no_records(empty_csv: Path) -> None:
    result = parse_plate_reader_csv(empty_csv)
    assert result.records.height == 0
    assert result.dead_letters == []


def test_header_only_file_yields_no_records(header_only_csv: Path) -> None:
    result = parse_plate_reader_csv(header_only_csv)
    assert result.records.height == 0
    assert result.dead_letters == []


def test_duplicate_well_ids_flagged_but_kept(duplicate_well_ids_csv: Path) -> None:
    result = parse_plate_reader_csv(duplicate_well_ids_csv)
    assert result.records.height == 3
    assert len(result.dead_letters) == 1

    dl = result.dead_letters[0]
    assert "duplicate well_id" in dl.reason
    assert dl.row_number == 3


def test_missing_file_raises() -> None:
    with pytest.raises(FileNotFoundError, match="not found"):
        parse_plate_reader_csv(Path("/nonexistent/plate.csv"))


def test_missing_required_columns_raises(tmp_path: Path) -> None:
    content = "well_id,absorbance\nA1,0.5\n"
    p = tmp_path / "bad_columns.csv"
    p.write_text(content)
    with pytest.raises(ValueError, match="missing required columns"):
        parse_plate_reader_csv(p)


def test_run_date_derived_from_timestamp_when_absent(tmp_path: Path) -> None:
    content = "well_id,absorbance,wavelength,timestamp\nA1,0.523,450.0,2026-01-15T09:00:00\n"
    p = tmp_path / "no_run_date.csv"
    p.write_text(content)
    result = parse_plate_reader_csv(p)
    row = result.records.row(0, named=True)
    assert row["run_date"] == "2026-01-15"
    assert row["operator"] == "unknown"
    assert row["method"] == "unknown"
    assert row["instrument"] == "plate_reader"


def test_empty_well_id_goes_to_dead_letter(tmp_path: Path) -> None:
    content = (
        "well_id,absorbance,wavelength,timestamp\n"
        ",0.523,450.0,2026-08-23T14:30:00\n"
        "A1,0.612,450.0,2026-08-23T14:30:05\n"
    )
    p = tmp_path / "empty_well_id.csv"
    p.write_text(content)
    result = parse_plate_reader_csv(p)
    assert result.records.height == 1
    assert len(result.dead_letters) == 1
    assert "missing well_id" in result.dead_letters[0].reason
