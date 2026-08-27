"""Cross-instrument join: plate_reader x qpcr, by well (BUILD_PLAN tasks
4.1-4.5).

Join key decision (task 4.1, full rationale in docs/schema_decisions.md):
`plate_reader.well_id == qpcr.well_position`, scoped to matching
`run_date`. Not `sample_id` — plate_reader has no such field. Not scoped by
`instrument` — the two connectors' `instrument` fields identify two
different physical devices and can never be equal to each other.

Known limitation, not hidden: `run_date` alone cannot distinguish two
different plates run on the same day. The harmonized schema has no
batch/experiment/plate identifier linking a specific plate-reader run to a
specific qPCR run. Adding one is a legitimate future schema v2 addition,
out of scope here.

The join can fan out: plate_reader permits duplicate well_ids (both rows
kept, flagged in dead-letters rather than dropped — see
connectors/plate_reader), so a single well/run_date can match more than one
plate_reader row. This module reflects that honestly instead of picking one
arbitrarily.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import polars as pl
import psycopg

_JOIN_KEYS = ("well", "run_date")


@dataclass(frozen=True, slots=True)
class JoinResult:
    """Outcome of join_plate_reader_qpcr().

    Two match rates, not one: plate_reader and qpcr are independent inputs
    that can (and typically do) have different row counts, so "the match
    rate" would be ambiguous about which side it's relative to.
    """

    matched: pl.DataFrame
    unmatched_plate_reader: pl.DataFrame
    unmatched_qpcr: pl.DataFrame
    plate_reader_match_rate: float
    qpcr_match_rate: float


def load_plate_reader_records(conn: psycopg.Connection[Any]) -> pl.DataFrame:
    """Read every plate_reader_records row into a Polars DataFrame."""
    return _load_table(conn, "plate_reader_records")


def load_qpcr_records(conn: psycopg.Connection[Any]) -> pl.DataFrame:
    """Read every qpcr_records row into a Polars DataFrame."""
    return _load_table(conn, "qpcr_records")


def _load_table(conn: psycopg.Connection[Any], table: str) -> pl.DataFrame:
    # table is always one of the two literal names above, never caller
    # input, so interpolating it here is not a SQL-injection risk.
    with conn.cursor() as cur:
        cur.execute(f"SELECT * FROM {table}")
        columns = [desc.name for desc in cur.description or []]
        rows = cur.fetchall()
    if not rows:
        return pl.DataFrame(schema=columns)
    return pl.DataFrame(rows, schema=columns, orient="row")


def join_plate_reader_qpcr(plate_reader: pl.DataFrame, qpcr: pl.DataFrame) -> JoinResult:
    """Join plate_reader and qpcr records by well (see module docstring for
    the join-key decision and its known limitation).

    Every plate_reader row and every qpcr row is accounted for: matched
    rows go in `matched`; everything else goes in exactly one of
    `unmatched_plate_reader` / `unmatched_qpcr`. Nothing is silently
    dropped — an inner join alone would lose exactly the rows this function
    exists to surface.

    Column collisions between the two harmonized envelopes (instrument,
    operator, method, source_file, transform_version, ingested_at) are
    resolved by suffixing qpcr's copies with `_qpcr` in `matched`;
    plate_reader's copies are left unsuffixed. `well_id`/`well_position`
    are both renamed to `well` (the join key) in every returned DataFrame.

    An empty side is handled without going through Polars' join at all:
    `load_plate_reader_records`/`load_qpcr_records` build an empty
    DataFrame from bare column names with no rows to infer real dtypes
    from (every column comes back `Null`-typed), which would make Polars
    reject the join outright on a dtype mismatch against the other side's
    real (e.g. `Utf8`) columns — even though the actual answer requires no
    join logic: if one side has zero rows, everything on the other side is
    definitionally unmatched.
    """
    if plate_reader.height == 0 or qpcr.height == 0:
        unmatched_pr = (
            plate_reader.rename({"well_id": "well"}) if plate_reader.height else plate_reader
        )
        unmatched_qp = qpcr.rename({"well_position": "well"}) if qpcr.height else qpcr
        return JoinResult(
            matched=pl.DataFrame(),
            unmatched_plate_reader=unmatched_pr,
            unmatched_qpcr=unmatched_qp,
            plate_reader_match_rate=0.0,
            qpcr_match_rate=0.0,
        )

    pr = plate_reader.with_row_index("_pr_row").rename({"well_id": "well"})
    qp = qpcr.with_row_index("_qp_row").rename({"well_position": "well"})

    matched_with_idx = pr.join(qp, on=list(_JOIN_KEYS), how="inner", suffix="_qpcr")
    unmatched_plate_reader = pr.join(qp, on=list(_JOIN_KEYS), how="anti").drop("_pr_row")
    unmatched_qpcr = qp.join(pr, on=list(_JOIN_KEYS), how="anti").drop("_qp_row")

    matched_pr_rows = matched_with_idx["_pr_row"].n_unique() if matched_with_idx.height else 0
    matched_qp_rows = matched_with_idx["_qp_row"].n_unique() if matched_with_idx.height else 0
    matched = matched_with_idx.drop(["_pr_row", "_qp_row"])

    plate_reader_match_rate = matched_pr_rows / pr.height if pr.height else 0.0
    qpcr_match_rate = matched_qp_rows / qp.height if qp.height else 0.0

    return JoinResult(
        matched=matched,
        unmatched_plate_reader=unmatched_plate_reader,
        unmatched_qpcr=unmatched_qpcr,
        plate_reader_match_rate=plate_reader_match_rate,
        qpcr_match_rate=qpcr_match_rate,
    )
