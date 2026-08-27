"""Tests for scripts.generate_sample_data (BUILD_PLAN task 6.1).

These tests double as a regression guard tying the demo dataset to the
real connector parsers: if a future connector change would silently break
`make demo`, the assertions on record/dead-letter counts here catch it,
not just a human eyeballing the demo output.
"""

from __future__ import annotations

from pathlib import Path

from analysis.cross_instrument_join import join_plate_reader_qpcr
from connectors.flow_cytometry.parser import parse_flow_cytometry_export
from connectors.hplc.parser import parse_hplc_report
from connectors.plate_reader.parser import parse_plate_reader_csv
from connectors.qpcr.parser import parse_qpcr_csv
from scripts.generate_sample_data import _build_parser, generate, main


def test_generate_writes_one_file_per_connector(tmp_path: Path) -> None:
    written = generate(tmp_path)
    assert {p.relative_to(tmp_path) for p in written} == {
        Path("plate_reader/plate_reader_run1.csv"),
        Path("qpcr/qpcr_run1.csv"),
        Path("hplc/hplc_run1.txt"),
        Path("flow_cytometry/flow_run1.txt"),
    }
    for path in written:
        assert path.exists()


def test_generate_is_deterministic(tmp_path: Path) -> None:
    """Running twice must produce byte-identical content — the whole
    point of a synthetic dataset instead of committing real files."""
    first_dir = tmp_path / "first"
    second_dir = tmp_path / "second"
    generate(first_dir)
    generate(second_dir)

    for relative in (
        "plate_reader/plate_reader_run1.csv",
        "qpcr/qpcr_run1.csv",
        "hplc/hplc_run1.txt",
        "flow_cytometry/flow_run1.txt",
    ):
        assert (first_dir / relative).read_text() == (second_dir / relative).read_text()


def test_main_cli_writes_to_the_given_out_dir(tmp_path: Path) -> None:
    exit_code = main(["--out-dir", str(tmp_path)])
    assert exit_code == 0
    assert (tmp_path / "plate_reader" / "plate_reader_run1.csv").exists()


def test_main_cli_defaults_out_dir_to_data_raw() -> None:
    """No --out-dir given must default to data/raw, matching AGENTS.md's
    RAW_DATA_DIR convention and every connector's expected input location."""
    args = _build_parser().parse_args([])
    assert args.out_dir == Path("data/raw")


def test_generated_plate_reader_csv_matches_documented_parser_behavior(tmp_path: Path) -> None:
    generate(tmp_path)
    result = parse_plate_reader_csv(tmp_path / "plate_reader" / "plate_reader_run1.csv")
    assert result.records.height == 9  # 8 wells + 1 duplicate re-read, both kept
    reasons = [dl.reason for dl in result.dead_letters]
    assert len(reasons) == 3
    assert any("non-numeric absorbance" in r for r in reasons)
    assert any("malformed timestamp" in r for r in reasons)
    assert any("duplicate well_id" in r for r in reasons)


def test_generated_qpcr_csv_matches_documented_parser_behavior(tmp_path: Path) -> None:
    generate(tmp_path)
    result = parse_qpcr_csv(tmp_path / "qpcr" / "qpcr_run1.csv")
    assert result.records.height == 14
    assert len(result.dead_letters) == 3
    # At least one genuinely null (no-amplification) Ct value, per the
    # generator's docstring — a valid outcome, not an error.
    assert None in result.records["ct_value"].to_list()


def test_generated_hplc_report_matches_documented_parser_behavior(tmp_path: Path) -> None:
    generate(tmp_path)
    result = parse_hplc_report(tmp_path / "hplc" / "hplc_run1.txt")
    assert result.records.height == 3
    assert len(result.dead_letters) == 1
    assert "non-numeric Area" in result.dead_letters[0].reason


def test_generated_flow_cytometry_export_matches_documented_parser_behavior(
    tmp_path: Path,
) -> None:
    generate(tmp_path)
    result = parse_flow_cytometry_export(tmp_path / "flow_cytometry" / "flow_run1.txt")
    assert result.records.height == 3
    assert len(result.dead_letters) == 1
    assert len(result.channels) == 3
    assert "non-numeric FSC-A" in result.dead_letters[0].reason


def test_generated_data_produces_a_realistic_join_with_both_unmatched_directions(
    tmp_path: Path,
) -> None:
    """Task 4.4-style validation of the demo dataset itself: the generated
    plate_reader/qpcr data must actually exercise the join's matched case
    and both unmatched directions, not just one of them."""
    generate(tmp_path)
    plate_reader = parse_plate_reader_csv(tmp_path / "plate_reader" / "plate_reader_run1.csv")
    qpcr = parse_qpcr_csv(tmp_path / "qpcr" / "qpcr_run1.csv")

    result = join_plate_reader_qpcr(plate_reader.records, qpcr.records)

    assert result.matched.height > 0
    assert result.unmatched_plate_reader.height > 0
    assert result.unmatched_qpcr.height > 0
    assert 0.0 < result.plate_reader_match_rate < 1.0
    assert 0.0 < result.qpcr_match_rate < 1.0
