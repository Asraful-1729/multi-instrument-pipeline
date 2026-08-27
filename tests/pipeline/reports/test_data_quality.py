"""Tests for pipeline.reports.data_quality (BUILD_PLAN task 6.3).

Isolation strategy differs from the rest of this test suite: this report
aggregates over entire tables by design (it reports on everything ever
loaded, not one run), so there's no per-test tag to scope queries by the
way other tests key off a unique source_file/run_date. Instead, the
`clean_db` fixture truncates every data table before each test — safe
because this runs against a dev/test Postgres, never production data, and
necessary for exact, deterministic assertions on computed stats.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import psycopg
import pytest

from connectors.flow_cytometry.parser import parse_flow_cytometry_export
from connectors.hplc.parser import parse_hplc_report
from connectors.plate_reader.parser import parse_plate_reader_csv
from connectors.qpcr.parser import parse_qpcr_csv
from pipeline.config import Settings
from pipeline.load import load_parse_result
from pipeline.reports.data_quality import collect_report_data, main, render_markdown, render_report
from scripts.generate_sample_data import generate

_TABLES = (
    "plate_reader_records",
    "hplc_records",
    "flow_cytometry_records",
    "qpcr_records",
    "dead_letters",
    "ingestion_runs",
)


@pytest.fixture
def clean_db(pg_conn: psycopg.Connection[Any]) -> psycopg.Connection[Any]:
    with pg_conn.cursor() as cur:
        cur.execute(f"TRUNCATE {', '.join(_TABLES)}")
    pg_conn.commit()
    return pg_conn


@pytest.mark.integration
def test_render_report_on_empty_database_does_not_crash(
    clean_db: psycopg.Connection[Any],
) -> None:
    report = render_report(clean_db)
    assert "# Data Quality Report" in report
    # 0/0 dead-letter and match rates must render as 0%, not raise
    # ZeroDivisionError or NaN.
    assert "0.0%" in report


@pytest.mark.integration
def test_render_report_includes_all_expected_sections(
    clean_db: psycopg.Connection[Any],
) -> None:
    report = render_report(clean_db)
    for heading in (
        "## Per-connector completeness and dead-letter rate",
        "## Outlier detection",
        "## Cross-instrument join",
        "## Ingestion run history",
    ):
        assert heading in report
    for connector in ("plate_reader", "hplc", "flow_cytometry", "qpcr"):
        assert connector in report


@pytest.mark.integration
def test_render_report_against_generated_sample_data(
    clean_db: psycopg.Connection[Any], tmp_path: Path
) -> None:
    """The golden-path integration test: load the exact synthetic dataset
    from scripts.generate_sample_data (already verified field-by-field in
    tests/scripts/test_generate_sample_data.py) and check the report's
    numbers against those same known-correct counts."""
    generate(tmp_path)
    settings = Settings(processed_data_dir=tmp_path / "processed")

    plate_reader = parse_plate_reader_csv(tmp_path / "plate_reader" / "plate_reader_run1.csv")
    qpcr = parse_qpcr_csv(tmp_path / "qpcr" / "qpcr_run1.csv")
    hplc = parse_hplc_report(tmp_path / "hplc" / "hplc_run1.txt")
    flow = parse_flow_cytometry_export(tmp_path / "flow_cytometry" / "flow_run1.txt")

    load_parse_result(clean_db, "plate_reader", plate_reader, settings=settings)
    load_parse_result(clean_db, "qpcr", qpcr, settings=settings)
    load_parse_result(clean_db, "hplc", hplc, settings=settings)
    load_parse_result(clean_db, "flow_cytometry", flow, settings=settings)

    report = render_report(clean_db)

    assert "| plate_reader | 9 | 3 |" in report
    assert "| qpcr | 14 | 3 |" in report
    assert "| hplc | 3 | 1 |" in report
    assert "| flow_cytometry | 3 | 1 |" in report

    # qpcr ct_value nulls: A3 and A6's TP53 rows are no-amplification.
    assert "| qpcr | ct_value | 0 | 2 |" in report

    assert "Matched rows: 14" in report
    assert "Unmatched plate_reader rows: 2" in report
    assert "Unmatched qpcr rows: 2" in report

    assert "| plate_reader | success | 1 |" in report
    assert "| qpcr | success | 1 |" in report


@pytest.mark.integration
def test_render_report_detects_a_genuine_outlier(
    clean_db: psycopg.Connection[Any], tmp_path: Path
) -> None:
    # A tight cluster of 10 "normal" values plus one extreme outlier.
    # Naive population-stdev z-scoring is contaminated by the outlier
    # itself, so it takes a real margin (verified numerically, not just
    # assumed) to actually clear a 3-sigma threshold at this sample size —
    # a handful of points a little off from each other isn't enough.
    normal_values = [0.38, 0.40, 0.41, 0.39, 0.42, 0.40, 0.41, 0.39, 0.40, 0.42]
    csv_path = tmp_path / "plate.csv"
    rows = [
        f"A{i},{value},450,2026-01-15T00:00:00" for i, value in enumerate(normal_values, start=1)
    ]
    rows.append("A11,20.0,450,2026-01-15T00:00:00")  # the outlier
    csv_path.write_text("well_id,absorbance,wavelength,timestamp\n" + "\n".join(rows) + "\n")
    result = parse_plate_reader_csv(csv_path)
    settings = Settings(processed_data_dir=tmp_path / "processed")
    load_parse_result(clean_db, "plate_reader", result, settings=settings)

    report = render_report(clean_db)

    assert "| plate_reader | absorbance | 1 | 0 |" in report


@pytest.mark.integration
def test_render_report_no_outliers_when_all_values_identical(
    clean_db: psycopg.Connection[Any], tmp_path: Path
) -> None:
    """Zero variance (every value identical) must report zero outliers,
    not raise a division-by-zero computing a z-score against a zero
    standard deviation."""
    csv_path = tmp_path / "plate.csv"
    rows = [f"A{i},0.40,450,2026-01-15T00:00:00" for i in range(1, 6)]
    csv_path.write_text("well_id,absorbance,wavelength,timestamp\n" + "\n".join(rows) + "\n")
    result = parse_plate_reader_csv(csv_path)
    settings = Settings(processed_data_dir=tmp_path / "processed")
    load_parse_result(clean_db, "plate_reader", result, settings=settings)

    report = render_report(clean_db)

    assert "| plate_reader | absorbance | 0 | 0 |" in report


@pytest.mark.integration
def test_main_writes_the_report_to_the_given_out_path(
    clean_db: psycopg.Connection[Any], tmp_path: Path
) -> None:
    out_path = tmp_path / "report.md"
    exit_code = main(["--out", str(out_path)])
    assert exit_code == 0
    assert out_path.exists()
    assert "# Data Quality Report" in out_path.read_text()


@pytest.mark.integration
def test_collect_report_data_returns_structured_data_matching_generated_sample(
    clean_db: psycopg.Connection[Any], tmp_path: Path
) -> None:
    """The query/format split: collect_report_data() must return the same
    underlying facts render_report()'s Markdown asserts elsewhere, as
    structured data a JSON API consumer can use directly."""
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

    data = collect_report_data(clean_db)

    stats_by_connector = {s.connector: s for s in data.stats}
    assert set(stats_by_connector) == {"plate_reader", "hplc", "flow_cytometry", "qpcr"}
    assert stats_by_connector["plate_reader"].records == 9
    assert stats_by_connector["plate_reader"].dead_letters == 3
    assert stats_by_connector["qpcr"].records == 14
    assert stats_by_connector["qpcr"].null_numeric_count == 2

    assert data.run_summary["plate_reader"] == {"success": 1}
    assert data.run_summary["qpcr"] == {"success": 1}

    assert data.join_result.matched.height == 14
    assert data.join_result.unmatched_plate_reader.height == 2
    assert data.join_result.unmatched_qpcr.height == 2


@pytest.mark.integration
def test_render_markdown_is_pure_and_equivalent_to_render_report(
    clean_db: psycopg.Connection[Any], tmp_path: Path
) -> None:
    """render_markdown() takes already-collected data and does no DB
    access of its own — feeding it the same ReportData collect_report_data
    produces must be byte-identical to calling render_report() directly."""
    csv_path = tmp_path / "plate.csv"
    csv_path.write_text("well_id,absorbance,wavelength,timestamp\nA1,0.5,450,2026-01-15T00:00:00\n")
    settings = Settings(processed_data_dir=tmp_path / "processed")
    load_parse_result(clean_db, "plate_reader", parse_plate_reader_csv(csv_path), settings=settings)

    fixed_time = collect_report_data(clean_db).generated_at
    data = collect_report_data(clean_db, generated_at=fixed_time)

    assert render_markdown(data) == render_report(clean_db, generated_at=fixed_time)
