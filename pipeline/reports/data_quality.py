"""Data-quality report generator (BUILD_PLAN task 6.3): completeness,
outlier, and dead-letter-rate stats per connector, plus 4.5's cross-
instrument join match rate — generated Markdown, not hand-written prose
that goes stale (which is also why the output file is gitignored: its
content is a snapshot of whatever's currently loaded, not a fact about the
repo).

Run via `make demo` (BUILD_PLAN task 6.2) or directly:
    python -m pipeline.reports.data_quality [--out docs/data_quality_report.md]
"""

from __future__ import annotations

import argparse
import statistics
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg

from analysis.cross_instrument_join import (
    JoinResult,
    join_plate_reader_qpcr,
    load_plate_reader_records,
    load_qpcr_records,
)
from pipeline.config import Settings
from pipeline.db import get_connection

# connector -> (records table, one representative numeric measurement
# column checked for outliers). Not every numeric column — one per
# connector is enough to demonstrate the check is real without this report
# turning into a generic profiler for every field in the schema.
_NUMERIC_FIELD: dict[str, tuple[str, str]] = {
    "plate_reader": ("plate_reader_records", "absorbance"),
    "hplc": ("hplc_records", "area"),
    "flow_cytometry": ("flow_cytometry_records", "fsc_a"),
    "qpcr": ("qpcr_records", "ct_value"),
}

# |value - mean| > this many standard deviations counts as an outlier.
_OUTLIER_Z_THRESHOLD = 3.0


@dataclass(frozen=True, slots=True)
class ConnectorStats:
    connector: str
    records: int
    dead_letters: int
    dead_letter_rate: float
    operator_known_rate: float
    numeric_field: str
    outlier_count: int
    null_numeric_count: int
    """For qpcr's ct_value specifically, this is the no-amplification
    count — a valid, distinct outcome (see docs/schema_decisions.md), not
    itself a data-quality problem. Reported here so a reviewer sees the
    number, with this docstring's context, rather than a bare 0/N."""


def _dead_letter_counts(conn: psycopg.Connection[Any]) -> dict[str, int]:
    with conn.cursor() as cur:
        cur.execute("SELECT connector, count(*) FROM dead_letters GROUP BY connector")
        return dict(cur.fetchall())


def _connector_stats(
    conn: psycopg.Connection[Any], connector: str, dead_letter_counts: dict[str, int]
) -> ConnectorStats:
    # table comes from the hardcoded _NUMERIC_FIELD map, never from caller
    # input, so interpolating it below is not a SQL-injection risk.
    table, numeric_field = _NUMERIC_FIELD[connector]
    with conn.cursor() as cur:
        cur.execute(f"SELECT count(*) FROM {table}")
        total = cur.fetchone()
        assert total is not None
        total_count = total[0]

        cur.execute(f"SELECT count(*) FILTER (WHERE operator != 'unknown') FROM {table}")
        known = cur.fetchone()
        assert known is not None
        known_operator_count = known[0]

        cur.execute(f'SELECT "{numeric_field}" FROM {table} WHERE "{numeric_field}" IS NOT NULL')
        values = [row[0] for row in cur.fetchall()]

        cur.execute(f'SELECT count(*) FROM {table} WHERE "{numeric_field}" IS NULL')
        nulls = cur.fetchone()
        assert nulls is not None
        null_count = nulls[0]

    outlier_count = 0
    if len(values) >= 2:
        mean = statistics.fmean(values)
        stdev = statistics.pstdev(values)
        if stdev > 0:
            outlier_count = sum(1 for v in values if abs(v - mean) > _OUTLIER_Z_THRESHOLD * stdev)

    dead_letters = dead_letter_counts.get(connector, 0)
    denominator = total_count + dead_letters
    dead_letter_rate = dead_letters / denominator if denominator else 0.0
    operator_known_rate = known_operator_count / total_count if total_count else 0.0

    return ConnectorStats(
        connector=connector,
        records=total_count,
        dead_letters=dead_letters,
        dead_letter_rate=dead_letter_rate,
        operator_known_rate=operator_known_rate,
        numeric_field=numeric_field,
        outlier_count=outlier_count,
        null_numeric_count=null_count,
    )


def _ingestion_run_summary(conn: psycopg.Connection[Any]) -> dict[str, dict[str, int]]:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT connector, status, count(*) FROM ingestion_runs GROUP BY connector, status"
        )
        rows = cur.fetchall()
    summary: dict[str, dict[str, int]] = {}
    for connector, status, count in rows:
        summary.setdefault(connector, {})[status] = count
    return summary


def _join_stats(conn: psycopg.Connection[Any]) -> JoinResult:
    plate_reader_df = load_plate_reader_records(conn)
    qpcr_df = load_qpcr_records(conn)
    return join_plate_reader_qpcr(plate_reader_df, qpcr_df)


@dataclass(frozen=True, slots=True)
class ReportData:
    """Everything render_markdown() needs, gathered once so it can be
    reused by more than one renderer (the CLI's Markdown output and the
    backend API's JSON response) without duplicating any query logic."""

    generated_at: datetime
    stats: list[ConnectorStats]
    run_summary: dict[str, dict[str, int]]
    join_result: JoinResult


def collect_report_data(
    conn: psycopg.Connection[Any], *, generated_at: datetime | None = None
) -> ReportData:
    """Query live Postgres for everything the report covers. No string
    formatting here — see render_markdown() for that — so a JSON consumer
    (the backend API) can use this data directly instead of parsing
    Markdown back apart."""
    generated_at = generated_at or datetime.now(UTC)
    dead_letter_counts = _dead_letter_counts(conn)
    connectors = sorted(_NUMERIC_FIELD)
    stats = [_connector_stats(conn, c, dead_letter_counts) for c in connectors]
    run_summary = _ingestion_run_summary(conn)
    join_result = _join_stats(conn)
    return ReportData(
        generated_at=generated_at, stats=stats, run_summary=run_summary, join_result=join_result
    )


def render_markdown(data: ReportData) -> str:
    """Pure string-building over already-queried data — no DB access, no
    file I/O — so it's directly unit-testable with hand-built ReportData
    fixtures, independent of collect_report_data()'s live-Postgres tests."""
    lines = [
        "# Data Quality Report",
        "",
        f"Generated: {data.generated_at.isoformat()}",
        "",
        "Generated by `pipeline/reports/data_quality.py` from live Postgres data —"
        " do not hand-edit; re-run `make demo` (or `python -m"
        " pipeline.reports.data_quality`) instead.",
        "",
        "## Per-connector completeness and dead-letter rate",
        "",
        "| Connector | Records | Dead letters | Dead-letter rate | Operator-known rate |",
        "|---|---|---|---|---|",
    ]
    for s in data.stats:
        lines.append(
            f"| {s.connector} | {s.records} | {s.dead_letters} | "
            f"{s.dead_letter_rate:.1%} | {s.operator_known_rate:.1%} |"
        )

    lines += [
        "",
        f"## Outlier detection (one numeric field per connector, |z| > {_OUTLIER_Z_THRESHOLD:.0f})",
        "",
        "| Connector | Field | Outliers | Nulls (qpcr: no-amplification, a valid outcome) |",
        "|---|---|---|---|",
    ]
    for s in data.stats:
        lines.append(
            f"| {s.connector} | {s.numeric_field} | {s.outlier_count} | {s.null_numeric_count} |"
        )

    join_result = data.join_result
    lines += [
        "",
        "## Cross-instrument join (plate_reader x qpcr, see docs/schema_decisions.md"
        " for the join-key decision)",
        "",
        f"- Matched rows: {join_result.matched.height}",
        f"- Unmatched plate_reader rows: {join_result.unmatched_plate_reader.height}",
        f"- Unmatched qpcr rows: {join_result.unmatched_qpcr.height}",
        f"- plate_reader match rate: {join_result.plate_reader_match_rate:.1%}",
        f"- qpcr match rate: {join_result.qpcr_match_rate:.1%}",
    ]

    lines += ["", "## Ingestion run history", "", "| Connector | Status | Count |", "|---|---|---|"]
    for connector in sorted(data.run_summary):
        for status, count in sorted(data.run_summary[connector].items()):
            lines.append(f"| {connector} | {status} | {count} |")

    return "\n".join(lines) + "\n"


def render_report(conn: psycopg.Connection[Any], *, generated_at: datetime | None = None) -> str:
    """Build the full Markdown report from live Postgres data. Thin
    wrapper kept for the CLI/existing callers — see collect_report_data()
    and render_markdown() for the two halves this now delegates to."""
    return render_markdown(collect_report_data(conn, generated_at=generated_at))


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("docs/data_quality_report.md"),
        help="Path to write the generated report to (default: docs/data_quality_report.md).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)

    settings = Settings()
    conn = get_connection(settings)
    try:
        report = render_report(conn)
    finally:
        conn.close()

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(report)
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
