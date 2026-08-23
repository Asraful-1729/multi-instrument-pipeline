"""Tests for the flow cytometry (FCS-style) export parser."""

from pathlib import Path

import pytest

from connectors.flow_cytometry.parser import parse_flow_cytometry_export

FCS_HEADER = (
    "Flow Cytometry Export\n"
    "====================\n"
    "Date: 2026-08-23\n"
    "Operator: jsmith\n"
    "Method: Immunophenotyping\n"
    "Instrument: BD FACSymphony\n"
    "\n"
)

FCS_CHANNELS = (
    "## Channels\n"
    "Channel: FSC-A\n"
    "  Detector: FSC\n"
    "  Voltage: 480\n"
    "Channel: SSC-A\n"
    "  Detector: SSC\n"
    "  Voltage: 420\n"
    "Channel: FITC-A\n"
    "  Detector: FITC\n"
    "  Voltage: 350\n"
    "  Compensation: 0.02\n"
    "\n"
)

FCS_TABLE_HEADER = "Event FSC-A SSC-A FITC-A\n"

FCS_DATA = (
    "1 12345.0 6789.0 125.3\n"
    "2 23456.0 7890.0 236.4\n"
    "3 34567.0 8901.0 347.5\n"
)

FCS_FOOTER = (
    "Total: 3 events\n"
    "End of Export\n"
)

FULL_EXPORT = FCS_HEADER + FCS_CHANNELS + FCS_TABLE_HEADER + FCS_DATA + FCS_FOOTER


@pytest.fixture
def fcs_file(tmp_path: Path) -> Path:
    p = tmp_path / "sample.fcs.txt"
    p.write_text(FULL_EXPORT)
    return p


@pytest.fixture
def fcs_no_channels(tmp_path: Path) -> Path:
    p = tmp_path / "no_channels.fcs.txt"
    p.write_text(FCS_HEADER + FCS_TABLE_HEADER + FCS_DATA + FCS_FOOTER)
    return p


@pytest.fixture
def fcs_truncated(tmp_path: Path) -> Path:
    p = tmp_path / "truncated.fcs.txt"
    p.write_text(FCS_HEADER + FCS_CHANNELS + FCS_TABLE_HEADER + FCS_FOOTER)
    return p


@pytest.fixture
def fcs_malformed(tmp_path: Path) -> Path:
    p = tmp_path / "malformed.fcs.txt"
    content = (
        FCS_HEADER
        + FCS_CHANNELS
        + FCS_TABLE_HEADER
        + "1 12345.0 6789.0 125.3\n"
        + "2 abc 7890.0 236.4\n"
        + "3 34567.0 xyz 347.5\n"
        + "4 45678.0 9012.0 458.6\n"
        + FCS_FOOTER
    )
    p.write_text(content)
    return p


@pytest.fixture
def fcs_unexpected_order(tmp_path: Path) -> Path:
    p = tmp_path / "reordered.fcs.txt"
    content = (
        FCS_HEADER
        + FCS_CHANNELS
        + "FITC-A SSC-A Event FSC-A\n"
        + "125.3 6789.0 1 12345.0\n"
        + "236.4 7890.0 2 23456.0\n"
        + FCS_FOOTER
    )
    p.write_text(content)
    return p


def test_happy_path(fcs_file: Path) -> None:
    result = parse_flow_cytometry_export(fcs_file)
    assert result.records.height == 3
    assert result.records["instrument"][0] == "BD FACSymphony"
    assert result.records["run_date"][0] == "2026-08-23"
    assert result.records["operator"][0] == "jsmith"
    assert result.records["method"][0] == "Immunophenotyping"
    assert result.records["event_number"][0] == "1"
    assert result.records["fsc_a"][0] == 12345.0
    assert result.records["ssc_a"][0] == 6789.0
    assert result.records["fitc_a"][0] == 125.3
    assert result.records["event_number"][2] == "3"
    assert result.records["fsc_a"][2] == 34567.0
    assert result.records["ssc_a"][2] == 8901.0
    assert result.records["fitc_a"][2] == 347.5
    assert result.records["source_file"][0] == str(fcs_file)
    assert result.records["transform_version"][0] == "1"
    assert result.records["ingested_at"][0] is not None
    assert len(result.dead_letters) == 0


def test_channel_metadata_extracted(fcs_file: Path) -> None:
    result = parse_flow_cytometry_export(fcs_file)
    assert len(result.channels) == 3
    assert result.channels[0]["name"] == "FSC-A"
    assert result.channels[0]["detector"] == "FSC"
    assert result.channels[0]["voltage"] == "480"
    assert result.channels[1]["name"] == "SSC-A"
    assert result.channels[1]["detector"] == "SSC"
    assert result.channels[1]["voltage"] == "420"
    assert result.channels[2]["name"] == "FITC-A"
    assert result.channels[2]["detector"] == "FITC"
    assert result.channels[2]["voltage"] == "350"
    assert result.channels[2]["compensation"] == "0.02"


def test_missing_channel_metadata_block(fcs_no_channels: Path) -> None:
    """A file with no '## Channels' marker yields an empty channel list."""
    result = parse_flow_cytometry_export(fcs_no_channels)
    assert result.records.height == 3
    assert result.channels == []
    assert len(result.dead_letters) == 0


def test_truncated_export_yields_dead_letter(fcs_truncated: Path) -> None:
    """Header present, zero data rows, footer lines present.

    Footer lines (non-numeric) are silently skipped.  The only dead-letter
    entry is the truncated-export sentinel.
    """
    result = parse_flow_cytometry_export(fcs_truncated)
    assert result.records.height == 0
    assert len(result.dead_letters) == 1
    assert "truncated export" in result.dead_letters[0].reason


def test_malformed_rows_go_to_dead_letter(fcs_malformed: Path) -> None:
    result = parse_flow_cytometry_export(fcs_malformed)
    assert result.records.height == 2
    assert len(result.dead_letters) == 2
    assert "non-numeric FSC-A" in result.dead_letters[0].reason
    assert "non-numeric SSC-A" in result.dead_letters[1].reason


def test_unexpected_column_order(fcs_unexpected_order: Path) -> None:
    result = parse_flow_cytometry_export(fcs_unexpected_order)
    assert result.records.height == 2
    assert result.records["event_number"][0] == "1"
    assert result.records["fsc_a"][0] == 12345.0
    assert result.records["ssc_a"][0] == 6789.0
    assert result.records["fitc_a"][0] == 125.3
    assert result.records["event_number"][1] == "2"
    assert result.records["fsc_a"][1] == 23456.0
    assert result.records["ssc_a"][1] == 7890.0
    assert result.records["fitc_a"][1] == 236.4


def test_empty_file_raises(tmp_path: Path) -> None:
    p = tmp_path / "empty.fcs.txt"
    p.write_text("")
    with pytest.raises(ValueError, match="empty"):
        parse_flow_cytometry_export(p)


def test_no_header_raises(tmp_path: Path) -> None:
    p = tmp_path / "no_header.fcs.txt"
    p.write_text("some random text\nno table here\n")
    with pytest.raises(ValueError, match="no recognizable"):
        parse_flow_cytometry_export(p)


def test_missing_file_raises(tmp_path: Path) -> None:
    p = tmp_path / "nonexistent.fcs.txt"
    with pytest.raises(FileNotFoundError):
        parse_flow_cytometry_export(p)


def test_missing_metadata_uses_defaults(tmp_path: Path) -> None:
    p = tmp_path / "no_meta.fcs.txt"
    content = (
        "Flow Cytometry Export\n"
        "====================\n"
        "\n"
        + FCS_TABLE_HEADER
        + "1 12345.0 6789.0 125.3\n"
        + FCS_FOOTER
    )
    p.write_text(content)
    result = parse_flow_cytometry_export(p)
    assert result.records.height == 1
    assert result.records["operator"][0] == "unknown"
    assert result.records["method"][0] == "unknown"
    assert result.records["instrument"][0] == "flow_cytometer"
    assert result.records["run_date"][0] is not None


def test_non_numeric_data_field_goes_to_dead_letter(tmp_path: Path) -> None:
    """A row with the right token count but a non-numeric data field is
    dead-lettered with a specific reason (not treated as footer)."""
    p = tmp_path / "non_numeric.fcs.txt"
    content = (
        FCS_HEADER
        + FCS_CHANNELS
        + FCS_TABLE_HEADER
        + "1 12345.0 6789.0 125.3\n"
        + "2 23456.0 7890.0 abc\n"
        + FCS_FOOTER
    )
    p.write_text(content)
    result = parse_flow_cytometry_export(p)
    assert result.records.height == 1
    assert len(result.dead_letters) == 1
    assert "non-numeric FITC-A" in result.dead_letters[0].reason
