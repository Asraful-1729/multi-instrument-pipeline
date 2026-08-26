"""Integration test: load_plate_reader_records/load_qpcr_records actually
read real loaded data back out of Postgres, and the full pipeline —
connector parse -> pipeline.load -> analysis join — works end to end
(BUILD_PLAN Stage 4, tying it to Stage 3's loader)."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

import polars as pl
import psycopg
import pytest

from analysis.cross_instrument_join import (
    join_plate_reader_qpcr,
    load_plate_reader_records,
    load_qpcr_records,
)
from connectors.plate_reader.parser import parse_plate_reader_csv
from connectors.qpcr.parser import parse_qpcr_csv
from pipeline.config import Settings
from pipeline.load import load_parse_result


def _unique_run_date(tmp_path: Path) -> str:
    # A distinct run_date per test invocation keeps this test's rows from
    # ever joining against another test's or another run's leftover rows
    # in the shared dev database (see tests/pipeline/conftest.py's
    # isolation strategy — same idea, applied via run_date since that's
    # the join's own scoping key, not source_file).
    return f"2026-01-01-{uuid.uuid4().hex[:8]}"


@pytest.mark.integration
def test_end_to_end_parse_load_join(pg_conn: psycopg.Connection[Any], tmp_path: Path) -> None:
    run_date = _unique_run_date(tmp_path)
    settings = Settings(processed_data_dir=tmp_path / "processed")

    # timestamp must stay a valid ISO 8601 value (the parser dead-letters
    # anything else); run_date is a separate, explicit column, so it's
    # free to carry this test's unique isolation tag.
    plate_csv = tmp_path / "plate.csv"
    plate_csv.write_text(
        "well_id,absorbance,wavelength,timestamp,run_date\n"
        f"A1,0.5,450,2026-01-01T00:00:00,{run_date}\n"
        f"A2,0.6,450,2026-01-01T00:00:00,{run_date}\n"
    )
    qpcr_csv = tmp_path / "qpcr.csv"
    qpcr_csv.write_text(
        "sample_id,ct,target,well_position,run_date\n"
        f"S1,22.4,GAPDH,A1,{run_date}\n"
        f"S2,,GAPDH,A9,{run_date}\n"  # A9: no plate_reader counterpart
    )

    plate_result = parse_plate_reader_csv(plate_csv)
    qpcr_result = parse_qpcr_csv(qpcr_csv)
    assert plate_result.records.height == 2
    assert qpcr_result.records.height == 2

    load_parse_result(pg_conn, "plate_reader", plate_result, settings=settings)
    load_parse_result(pg_conn, "qpcr", qpcr_result, settings=settings)

    # Loaded straight back out of Postgres, then scoped to this test's own
    # run_date — the shared dev database accumulates rows across test runs,
    # so without this filter the join would see every prior test's data too.
    plate_reader_df = load_plate_reader_records(pg_conn).filter(pl.col("run_date") == run_date)
    qpcr_df = load_qpcr_records(pg_conn).filter(pl.col("run_date") == run_date)
    assert plate_reader_df.height == 2
    assert qpcr_df.height == 2

    result = join_plate_reader_qpcr(plate_reader_df, qpcr_df)

    assert result.matched.height == 1
    assert result.matched["well"].to_list() == ["A1"]
    assert result.unmatched_plate_reader["well"].to_list() == ["A2"]
    assert result.unmatched_qpcr["well"].to_list() == ["A9"]
