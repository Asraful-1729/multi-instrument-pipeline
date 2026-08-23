"""Tests for the HPLC report parser."""

from __future__ import annotations

from pathlib import Path

import pytest

from connectors.hplc.parser import parse_hplc_report

HPLC_HEADER = "Acme HPLC System Report\n"
HPLC_META = "Date: 2026-08-23\nOperator: jsmith\nMethod: C18-250\nInstrument: Acme 1200\n"
HPLC_TABLE_HEADER = "Peak RetTime Area Area% Height\n"
HPLC_ROWS = (
    "1 2.345 15234.5 45.2 890.1\n"
    "2 4.567 11223.8 33.1 654.3\n"
    "3 7.891 6543.2 19.3 321.7\n"
)
HPLC_FOOTER = "Total: 3 peaks\nEnd of Report\n"


@pytest.fixture()
def happy_path_report(tmp_path: Path) -> Path:
    content = HPLC_HEADER + HPLC_META + HPLC_TABLE_HEADER + HPLC_ROWS + HPLC_FOOTER
    p = tmp_path / "hplc_happy.txt"
    p.write_text(content)
    return p


@pytest.fixture()
def truncated_report(tmp_path: Path) -> Path:
    """Header present but zero data rows (truncated report)."""
    content = HPLC_HEADER + HPLC_META + HPLC_TABLE_HEADER + HPLC_FOOTER
    p = tmp_path / "hplc_truncated.txt"
    p.write_text(content)
    return p


@pytest.fixture()
def unexpected_column_order_report(tmp_path: Path) -> Path:
    """Columns in a different order than the standard layout."""
    content = (
        HPLC_HEADER
        + HPLC_META
        + "Height Area% Area RetTime Peak\n"
        + "890.1 45.2 15234.5 2.345 1\n"
        + "654.3 33.1 11223.8 4.567 2\n"
        + HPLC_FOOTER
    )
    p = tmp_path / "hplc_reorder.txt"
    p.write_text(content)
    return p


@pytest.fixture()
def malformed_rows_report(tmp_path: Path) -> Path:
    content = (
        HPLC_HEADER
        + HPLC_META
        + HPLC_TABLE_HEADER
        + "1 2.345 15234.5 45.2 890.1\n"
        + "2 not_a_number 11223.8 33.1 654.3\n"
        + "3 7.891 abc 19.3 321.7\n"
        + "4 9.012 5000.0 xyz 400.0\n"
        + HPLC_FOOTER
    )
    p = tmp_path / "hplc_malformed.txt"
    p.write_text(content)
    return p


@pytest.fixture()
def empty_report(tmp_path: Path) -> Path:
    p = tmp_path / "hplc_empty.txt"
    p.write_text("")
    return p


@pytest.fixture()
def no_header_report(tmp_path: Path) -> Path:
    content = "Just some random text\nNo table here\n"
    p = tmp_path / "hplc_no_header.txt"
    p.write_text(content)
    return p


@pytest.fixture()
def no_metadata_report(tmp_path: Path) -> Path:
    """Report with data table but no Date/Operator/Method/Instrument lines."""
    content = HPLC_TABLE_HEADER + HPLC_ROWS + HPLC_FOOTER
    p = tmp_path / "hplc_no_meta.txt"
    p.write_text(content)
    return p


def test_happy_path(happy_path_report: Path) -> None:
    result = parse_hplc_report(happy_path_report)
    assert result.records.height == 3
    assert result.dead_letters == []
    assert result.source_file == str(happy_path_report)

    row = result.records.row(0, named=True)
    assert row["peak_number"] == "1"
    assert row["retention_time"] == pytest.approx(2.345)
    assert row["area"] == pytest.approx(15234.5)
    assert row["area_percent"] == pytest.approx(45.2)
    assert row["height"] == pytest.approx(890.1)
    assert row["instrument"] == "Acme 1200"
    assert row["run_date"] == "2026-08-23"
    assert row["operator"] == "jsmith"
    assert row["method"] == "C18-250"
    assert row["source_file"] == str(happy_path_report)
    assert row["transform_version"] == "1"
    assert row["ingested_at"]


def test_truncated_report_yields_dead_letter(truncated_report: Path) -> None:
    """Header present, zero data rows, footer lines present.

    Footer lines (non-numeric) are silently skipped.  The only dead-letter
    entry is the truncated-report sentinel.
    """
    result = parse_hplc_report(truncated_report)
    assert result.records.height == 0
    assert len(result.dead_letters) == 1
    assert "truncated report" in result.dead_letters[0].reason


def test_unexpected_column_order(unexpected_column_order_report: Path) -> None:
    """Parser should handle columns in any order."""
    result = parse_hplc_report(unexpected_column_order_report)
    assert result.records.height == 2
    assert result.dead_letters == []

    row = result.records.row(0, named=True)
    assert row["peak_number"] == "1"
    assert row["retention_time"] == pytest.approx(2.345)
    assert row["area"] == pytest.approx(15234.5)
    assert row["area_percent"] == pytest.approx(45.2)
    assert row["height"] == pytest.approx(890.1)


def test_malformed_rows_go_to_dead_letter(malformed_rows_report: Path) -> None:
    result = parse_hplc_report(malformed_rows_report)
    assert result.records.height == 1
    assert len(result.dead_letters) == 3

    reasons = [dl.reason for dl in result.dead_letters]
    assert any("non-numeric RetTime" in r for r in reasons)
    assert any("non-numeric Area" in r for r in reasons)
    assert any("non-numeric Area%" in r for r in reasons)

    valid_row = result.records.row(0, named=True)
    assert valid_row["peak_number"] == "1"


def test_empty_file_raises(empty_report: Path) -> None:
    with pytest.raises(ValueError, match="empty"):
        parse_hplc_report(empty_report)


def test_no_header_raises(no_header_report: Path) -> None:
    with pytest.raises(ValueError, match="no recognizable data-table header"):
        parse_hplc_report(no_header_report)


def test_missing_file_raises() -> None:
    with pytest.raises(FileNotFoundError, match="not found"):
        parse_hplc_report(Path("/nonexistent/hplc.txt"))


def test_missing_metadata_uses_defaults(no_metadata_report: Path) -> None:
    result = parse_hplc_report(no_metadata_report)
    assert result.records.height == 3

    row = result.records.row(0, named=True)
    assert row["operator"] == "unknown"
    assert row["method"] == "unknown"
    assert row["instrument"] == "hplc"
    # run_date should be derived from file mtime (today's date)
    assert row["run_date"]


def test_non_numeric_data_field_goes_to_dead_letter(tmp_path: Path) -> None:
    """A row with the right token count but a non-numeric data field is
    dead-lettered with a specific reason (not treated as footer)."""
    content = (
        HPLC_HEADER
        + HPLC_META
        + HPLC_TABLE_HEADER
        + "1 2.345 15234.5 45.2 890.1\n"
        + "2 4.567 abc 33.1 654.3\n"
        + HPLC_FOOTER
    )
    p = tmp_path / "hplc_non_numeric.txt"
    p.write_text(content)
    result = parse_hplc_report(p)
    assert result.records.height == 1
    assert len(result.dead_letters) == 1
    assert "non-numeric Area" in result.dead_letters[0].reason
