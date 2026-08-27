"""Tests for analysis.cross_instrument_join (BUILD_PLAN tasks 4.2-4.5).

Join-key decision under test: plate_reader.well_id == qpcr.well_position,
scoped to matching run_date (see docs/schema_decisions.md and the module
docstring for why, and for the known run_date-alone-can't-distinguish-two-
same-day-plates limitation this doesn't attempt to solve).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, cast

import polars as pl

from analysis.cross_instrument_join import _load_table, join_plate_reader_qpcr


def _plate_reader_row(
    well_id: str, run_date: str = "2026-08-23", instrument: str = "BioTek Synergy H1"
) -> dict[str, object]:
    return {
        "instrument": instrument,
        "run_date": run_date,
        "operator": "jsmith",
        "method": "endpoint",
        "well_id": well_id,
        "absorbance": 0.5,
        "wavelength": 450.0,
        "timestamp": f"{run_date}T00:00:00",
        "source_file": "plate.csv",
        "transform_version": "1",
        "ingested_at": "2026-08-26T00:00:00+00:00",
    }


def _qpcr_row(
    well_position: str,
    sample_id: str = "S1",
    target: str = "GAPDH",
    ct_value: float | None = 22.4,
    run_date: str = "2026-08-23",
) -> dict[str, object]:
    return {
        "instrument": "QuantStudio5",
        "run_date": run_date,
        "operator": "jsmith",
        "method": "sybr",
        "sample_id": sample_id,
        "ct_value": ct_value,
        "target": target,
        "well_position": well_position,
        "source_file": "qpcr.csv",
        "transform_version": "1",
        "ingested_at": "2026-08-26T00:00:00+00:00",
    }


def _df(rows: list[dict[str, object]]) -> pl.DataFrame:
    return pl.DataFrame(rows)


def test_matches_by_well_id_and_run_date() -> None:
    pr = _df([_plate_reader_row("A1")])
    qp = _df([_qpcr_row("A1")])

    result = join_plate_reader_qpcr(pr, qp)

    assert result.matched.height == 1
    assert result.matched["well"].to_list() == ["A1"]
    assert result.matched["sample_id"].to_list() == ["S1"]
    assert result.unmatched_plate_reader.height == 0
    assert result.unmatched_qpcr.height == 0
    assert result.plate_reader_match_rate == 1.0
    assert result.qpcr_match_rate == 1.0


def test_join_fans_out_across_multiple_qpcr_targets_for_one_well() -> None:
    """A well can legitimately have qpcr results for more than one target
    on the same run — the join must produce one matched row per target,
    not collapse or arbitrarily pick one."""
    pr = _df([_plate_reader_row("A1")])
    qp = _df([_qpcr_row("A1", target="GAPDH"), _qpcr_row("A1", target="ACTB")])

    result = join_plate_reader_qpcr(pr, qp)

    assert result.matched.height == 2
    assert set(result.matched["target"].to_list()) == {"GAPDH", "ACTB"}
    assert result.plate_reader_match_rate == 1.0
    assert result.qpcr_match_rate == 1.0


def test_typo_d_well_id_is_reported_unmatched_not_dropped() -> None:
    """Task 4.4: a mismatched key must surface in both unmatched reports,
    never silently disappear."""
    pr = _df([_plate_reader_row("A1")])
    qp = _df([_qpcr_row("A1-typo")])

    result = join_plate_reader_qpcr(pr, qp)

    assert result.matched.height == 0
    assert result.unmatched_plate_reader["well"].to_list() == ["A1"]
    assert result.unmatched_qpcr["well"].to_list() == ["A1-typo"]
    assert result.plate_reader_match_rate == 0.0
    assert result.qpcr_match_rate == 0.0


def test_mismatched_run_date_is_reported_unmatched_not_dropped() -> None:
    """Task 4.4: same well label, different run_date, must not match — a
    plate reader run and a qpcr run on different days are not the same
    physical plate, even if a well label coincidentally repeats."""
    pr = _df([_plate_reader_row("A1", run_date="2026-08-23")])
    qp = _df([_qpcr_row("A1", run_date="2026-08-24")])

    result = join_plate_reader_qpcr(pr, qp)

    assert result.matched.height == 0
    assert result.unmatched_plate_reader.height == 1
    assert result.unmatched_qpcr.height == 1


def test_empty_well_position_never_matches() -> None:
    """A qpcr row with no well_position (column absent from source, or
    present-but-empty per connectors/qpcr's plate-layout-mismatch handling)
    must never spuriously match, since plate_reader's well_id is always
    non-empty by construction."""
    pr = _df([_plate_reader_row("A1")])
    qp = _df([_qpcr_row("")])

    result = join_plate_reader_qpcr(pr, qp)

    assert result.matched.height == 0
    assert result.unmatched_qpcr.height == 1


def test_duplicate_plate_reader_well_id_fans_out_to_both_rows() -> None:
    """plate_reader permits duplicate well_ids (a re-read well; both rows
    kept, not deduplicated — see connectors/plate_reader). A qpcr row for
    that well/run_date must match both, not arbitrarily pick one."""
    pr = _df([_plate_reader_row("A1"), _plate_reader_row("A1")])
    qp = _df([_qpcr_row("A1")])

    result = join_plate_reader_qpcr(pr, qp)

    assert result.matched.height == 2
    assert result.plate_reader_match_rate == 1.0
    assert result.qpcr_match_rate == 1.0


def test_match_rates_are_independent_and_based_on_distinct_input_rows() -> None:
    pr = _df([_plate_reader_row("A1"), _plate_reader_row("A2"), _plate_reader_row("A3")])
    qp = _df([_qpcr_row("A1"), _qpcr_row("A1", target="ACTB"), _qpcr_row("ZZ99")])

    result = join_plate_reader_qpcr(pr, qp)

    # A1 matches (fanning out to 2 rows via 2 targets, but that's still
    # only 1 distinct plate_reader row and 2 distinct qpcr rows matched).
    assert result.matched.height == 2
    assert result.plate_reader_match_rate == 1 / 3  # only A1 of 3 wells matched
    assert result.qpcr_match_rate == 2 / 3  # 2 of 3 qpcr rows matched (not ZZ99)
    assert result.unmatched_plate_reader["well"].to_list() == ["A2", "A3"]
    assert result.unmatched_qpcr["well"].to_list() == ["ZZ99"]


def test_empty_inputs_produce_zero_match_rate_not_a_crash() -> None:
    pr = _df([_plate_reader_row("A1")]).clear()
    qp = _df([_qpcr_row("A1")]).clear()

    result = join_plate_reader_qpcr(pr, qp)

    assert result.matched.height == 0
    assert result.plate_reader_match_rate == 0.0
    assert result.qpcr_match_rate == 0.0


def test_empty_untyped_side_does_not_crash_on_a_dtype_mismatch() -> None:
    """Regression test: load_plate_reader_records/load_qpcr_records build
    an empty DataFrame from bare column names with zero rows to infer real
    dtypes from (every column comes back Null-typed) — unlike `.clear()`
    above, which preserves the original dtypes. That Null-vs-Utf8 mismatch
    against the non-empty side's real `well` column used to make Polars
    reject the join outright with a SchemaError."""
    pr = _df([_plate_reader_row("A1")])
    qp = pl.DataFrame(schema=["sample_id", "ct_value", "target", "well_position", "run_date"])

    result = join_plate_reader_qpcr(pr, qp)

    assert result.matched.height == 0
    assert result.unmatched_plate_reader.height == 1
    assert result.unmatched_qpcr.height == 0
    assert result.plate_reader_match_rate == 0.0
    assert result.qpcr_match_rate == 0.0


def test_matched_columns_disambiguate_shared_envelope_fields() -> None:
    """Both sides' overlapping envelope fields (instrument, operator,
    method, source_file, transform_version, ingested_at) must both survive
    in the matched output, not silently overwrite one another."""
    pr = _df([_plate_reader_row("A1", instrument="BioTek Synergy H1")])
    qp = _df([_qpcr_row("A1")])

    result = join_plate_reader_qpcr(pr, qp)

    assert result.matched["instrument"].to_list() == ["BioTek Synergy H1"]
    assert result.matched["instrument_qpcr"].to_list() == ["QuantStudio5"]


@dataclass(frozen=True, slots=True)
class _FakeColumn:
    name: str


class _FakeCursor:
    def __init__(self, columns: list[_FakeColumn], rows: list[tuple[object, ...]]) -> None:
        self.description = columns
        self._rows = rows

    def execute(self, _sql: str) -> None:
        pass

    def fetchall(self) -> list[tuple[object, ...]]:
        return self._rows

    def __enter__(self) -> _FakeCursor:
        return self

    def __exit__(self, *_exc_info: object) -> Literal[False]:
        return False


class _FakeConnection:
    def __init__(self, columns: list[_FakeColumn], rows: list[tuple[object, ...]]) -> None:
        self._columns = columns
        self._rows = rows

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self._columns, self._rows)


def test_load_table_handles_an_entirely_empty_table_without_crashing() -> None:
    """A table with zero rows (e.g. before any load has ever run) must
    come back as an empty DataFrame with the right columns, not crash —
    not naturally reachable via the live-Postgres integration tests, since
    the shared dev database accumulates rows across test runs."""
    fake_conn = _FakeConnection([_FakeColumn("well_id"), _FakeColumn("run_date")], [])

    df = _load_table(cast(Any, fake_conn), "plate_reader_records")

    assert df.height == 0
    assert df.columns == ["well_id", "run_date"]
