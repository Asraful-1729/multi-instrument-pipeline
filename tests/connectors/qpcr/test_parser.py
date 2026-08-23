"""Tests for the qPCR CSV parser."""

from __future__ import annotations

from pathlib import Path

import pytest

from connectors.qpcr.parser import parse_qpcr_csv

HEADER = "sample_id,ct,target,operator,method,instrument,run_date,well_position\n"


def _write_csv(tmp_path: Path, content: str) -> Path:
    p = tmp_path / "qpcr_test.csv"
    p.write_text(content)
    return p


def test_happy_path(tmp_path: Path) -> None:
    csv = (
        HEADER
        + "S1,25.3,GAPDH,jdoe,standard,qpcr_01,2026-08-20,A1\n"
        + "S2,30.1,ACTB,jdoe,standard,qpcr_01,2026-08-20,A2\n"
    )
    path = _write_csv(tmp_path, csv)
    result = parse_qpcr_csv(path)

    assert len(result.records) == 2
    assert result.records["sample_id"].to_list() == ["S1", "S2"]
    assert result.records["ct_value"].to_list() == [25.3, 30.1]
    assert result.records["target"].to_list() == ["GAPDH", "ACTB"]
    assert result.records["operator"].to_list() == ["jdoe", "jdoe"]
    assert result.records["instrument"].to_list() == ["qpcr_01", "qpcr_01"]
    assert result.records["run_date"].to_list() == ["2026-08-20", "2026-08-20"]
    assert result.records["well_position"].to_list() == ["A1", "A2"]
    assert result.records["source_file"].to_list() == [str(path)] * 2
    assert result.records["transform_version"].to_list() == ["1", "1"]
    assert result.records["ingested_at"].to_list() != ["", ""]
    assert result.dead_letters == []
    assert result.source_file == str(path)


def test_null_ct_no_amplification(tmp_path: Path) -> None:
    csv = (
        HEADER
        + "S1,,GAPDH,jdoe,standard,qpcr_01,2026-08-20,A1\n"
        + "S2,28.0,ACTB,jdoe,standard,qpcr_01,2026-08-20,A2\n"
    )
    path = _write_csv(tmp_path, csv)
    result = parse_qpcr_csv(path)

    assert len(result.records) == 2
    ct_values = result.records["ct_value"].to_list()
    assert ct_values[0] is None
    assert ct_values[1] == 28.0
    assert result.records["sample_id"].to_list() == ["S1", "S2"]
    assert result.dead_letters == []


def test_missing_sample_id_dead_letter(tmp_path: Path) -> None:
    csv = (
        HEADER
        + ",25.3,GAPDH,jdoe,standard,qpcr_01,2026-08-20,A1\n"
        + "S2,30.1,ACTB,jdoe,standard,qpcr_01,2026-08-20,A2\n"
    )
    path = _write_csv(tmp_path, csv)
    result = parse_qpcr_csv(path)

    assert len(result.records) == 1
    assert len(result.dead_letters) == 1
    assert result.dead_letters[0].row_number == 2
    assert "missing sample_id" in result.dead_letters[0].reason


def test_missing_target_dead_letter(tmp_path: Path) -> None:
    csv = (
        HEADER
        + "S1,25.3,,jdoe,standard,qpcr_01,2026-08-20,A1\n"
    )
    path = _write_csv(tmp_path, csv)
    result = parse_qpcr_csv(path)

    assert len(result.records) == 0
    assert len(result.dead_letters) == 1
    assert "missing target" in result.dead_letters[0].reason


def test_non_numeric_ct_dead_letter(tmp_path: Path) -> None:
    csv = (
        HEADER
        + "S1,not_a_number,GAPDH,jdoe,standard,qpcr_01,2026-08-20,A1\n"
    )
    path = _write_csv(tmp_path, csv)
    result = parse_qpcr_csv(path)

    assert len(result.records) == 0
    assert len(result.dead_letters) == 1
    assert "non-numeric ct" in result.dead_letters[0].reason


def test_plate_layout_mismatch_flagged(tmp_path: Path) -> None:
    csv = (
        HEADER
        + "S1,25.3,GAPDH,jdoe,standard,qpcr_01,2026-08-20,\n"
        + "S2,30.1,ACTB,jdoe,standard,qpcr_01,2026-08-20,A2\n"
    )
    path = _write_csv(tmp_path, csv)
    result = parse_qpcr_csv(path)

    assert len(result.records) == 2
    assert len(result.dead_letters) == 1
    assert "plate-layout mismatch" in result.dead_letters[0].reason
    assert result.records["sample_id"].to_list() == ["S1", "S2"]


def test_empty_file(tmp_path: Path) -> None:
    path = _write_csv(tmp_path, "")
    result = parse_qpcr_csv(path)

    assert len(result.records) == 0
    assert result.dead_letters == []
    assert result.source_file == str(path)


def test_header_only_file(tmp_path: Path) -> None:
    path = _write_csv(tmp_path, HEADER)
    result = parse_qpcr_csv(path)

    assert len(result.records) == 0
    assert result.dead_letters == []


def test_missing_required_column_raises(tmp_path: Path) -> None:
    csv = "sample_id,operator\nS1,jdoe\n"
    path = _write_csv(tmp_path, csv)

    with pytest.raises(ValueError, match="missing required columns"):
        parse_qpcr_csv(path)


def test_file_not_found_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        parse_qpcr_csv(tmp_path / "nonexistent.csv")


def test_defaults_applied_when_optional_columns_absent(tmp_path: Path) -> None:
    csv = "sample_id,ct,target\nS1,25.3,GAPDH\n"
    path = _write_csv(tmp_path, csv)
    result = parse_qpcr_csv(path)

    assert len(result.records) == 1
    row = result.records.row(0, named=True)
    assert row["operator"] == "unknown"
    assert row["method"] == "unknown"
    assert row["instrument"] == "qpcr"
    assert row["well_position"] == ""
    assert row["run_date"] != ""


def test_run_date_derived_from_timestamp(tmp_path: Path) -> None:
    csv = (
        "sample_id,ct,target,timestamp\n"
        "S1,25.3,GAPDH,2026-07-15T10:30:00\n"
    )
    path = _write_csv(tmp_path, csv)
    result = parse_qpcr_csv(path)

    assert len(result.records) == 1
    assert result.records["run_date"].to_list() == ["2026-07-15"]


def test_transform_version_from_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRANSFORM_VERSION", "3")
    csv = HEADER + "S1,25.3,GAPDH,jdoe,standard,qpcr_01,2026-08-20,A1\n"
    path = _write_csv(tmp_path, csv)
    result = parse_qpcr_csv(path)

    assert result.records["transform_version"].to_list() == ["3"]
