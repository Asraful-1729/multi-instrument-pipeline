"""Loads a connector's ParseResult into Postgres and Parquet, under a full
per-run audit trail (BUILD_PLAN tasks 3.2, 3.3, 3.5).

Traceability note: a harmonized record can be traced back to its exact
`source_file`, `transform_version`, `run_id`, and content (`row_hash`) —
but NOT to a numeric source row/line number. Only dead-lettered rows carry
`row_number` (see each connector's `DeadLetter` dataclass); a successfully
parsed record's dict never included one to begin with (BUILD_PLAN.md's
Stage 3 acceptance text says "row number" — this loader can't deliver more
precision than the connectors give it). Adding `row_number` to every
harmonized record would need touching all four connectors' output shape,
which is a schema v1 field addition — out of scope here, and deliberately
not done as a quiet in-place edit to an already-committed schema version
(see ADR 0001). Tracked as a real gap, not silently glossed over.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

import polars as pl
import psycopg
import structlog

from connectors.flow_cytometry.parser import parse_flow_cytometry_export
from connectors.hplc.parser import parse_hplc_report
from connectors.plate_reader.parser import parse_plate_reader_csv
from connectors.qpcr.parser import parse_qpcr_csv
from pipeline.config import Settings

logger = structlog.get_logger(__name__)


class DeadLetterLike(Protocol):
    """Structural match for each connector's own DeadLetter dataclass.

    Declared as read-only properties (not plain attributes) so frozen
    dataclasses satisfy it — a Protocol's plain attributes are invariant
    and require a *settable* attribute, which a frozen dataclass doesn't
    have.
    """

    @property
    def row_number(self) -> int: ...
    @property
    def raw_row(self) -> object: ...
    @property
    def reason(self) -> str: ...


class ParseResultLike(Protocol):
    """Structural match for each connector's own ParseResult dataclass.

    `dead_letters` is typed as a covariant Sequence, not list, so
    e.g. list[DeadLetter] (a concrete connector's exact dead-letter type)
    satisfies list[DeadLetterLike] here despite list's invariance.
    """

    @property
    def records(self) -> pl.DataFrame: ...
    @property
    def dead_letters(self) -> Sequence[DeadLetterLike]: ...
    @property
    def source_file(self) -> str: ...


# connector name -> (Postgres table, ordered non-managed column list).
# "Managed" columns (id, run_id, row_hash, loaded_at) are set by the loader
# itself, not read from the harmonized record.
_CONNECTOR_TABLES: dict[str, tuple[str, tuple[str, ...]]] = {
    "plate_reader": (
        "plate_reader_records",
        (
            "instrument",
            "run_date",
            "operator",
            "method",
            "well_id",
            "absorbance",
            "wavelength",
            "timestamp",
            "source_file",
            "transform_version",
            "ingested_at",
        ),
    ),
    "hplc": (
        "hplc_records",
        (
            "instrument",
            "run_date",
            "operator",
            "method",
            "peak_number",
            "retention_time",
            "area",
            "area_percent",
            "height",
            "source_file",
            "transform_version",
            "ingested_at",
        ),
    ),
    "flow_cytometry": (
        "flow_cytometry_records",
        (
            "instrument",
            "run_date",
            "operator",
            "method",
            "event_number",
            "fsc_a",
            "ssc_a",
            "fitc_a",
            "source_file",
            "transform_version",
            "ingested_at",
        ),
    ),
    "qpcr": (
        "qpcr_records",
        (
            "instrument",
            "run_date",
            "operator",
            "method",
            "sample_id",
            "ct_value",
            "target",
            "well_position",
            "source_file",
            "transform_version",
            "ingested_at",
        ),
    ),
}

# connector name -> its parse function. Public (used by pipeline.cli and
# pipeline.dag, not just this module) — explicit, not auto-detected from
# file extension/content: several connectors' raw formats are plain text
# with no reliable distinguishing signature, so guessing would be fragile
# in exactly the way AGENTS.md's "no silent failure" standard rules out.
PARSERS: dict[str, Callable[[Path], ParseResultLike]] = {
    "plate_reader": parse_plate_reader_csv,
    "hplc": parse_hplc_report,
    "flow_cytometry": parse_flow_cytometry_export,
    "qpcr": parse_qpcr_csv,
}


@dataclass(frozen=True, slots=True)
class LoadSummary:
    """Outcome of one load_parse_result() call."""

    run_id: uuid.UUID
    connector: str
    source_file: str
    records_loaded: int
    records_skipped_duplicate: int
    dead_letter_count: int
    parquet_path: Path | None


def _row_hash(record: dict[str, Any]) -> str:
    """Stable content hash of a harmonized record, excluding `ingested_at`
    (which changes on every parse of the same source data, and would
    otherwise make every re-parse of identical source data hash
    differently, defeating idempotency)."""
    hashable = {k: v for k, v in record.items() if k != "ingested_at"}
    canonical = json.dumps(hashable, sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _load_records(
    conn: psycopg.Connection[Any],
    table: str,
    columns: tuple[str, ...],
    run_id: uuid.UUID,
    records: pl.DataFrame,
) -> tuple[int, int]:
    """Upsert every row of *records* into *table* on (source_file,
    row_hash). Returns (rows_inserted, rows_skipped_as_duplicate)."""
    if records.height == 0:
        return 0, 0

    # table/columns come from the hardcoded _CONNECTOR_TABLES map, never
    # from caller input, so interpolating them here is not a SQL-injection
    # risk — only the row *values* below are user/source-file-derived, and
    # those are always passed as %s parameters, never interpolated.
    quoted_columns = ", ".join(f'"{c}"' for c in columns)
    placeholders = ", ".join(["%s"] * (len(columns) + 2))  # + run_id, row_hash
    insert_sql = (
        f"INSERT INTO {table} (run_id, row_hash, {quoted_columns}) "
        f"VALUES ({placeholders}) "
        "ON CONFLICT (source_file, row_hash) DO NOTHING"
    )

    inserted = 0
    skipped = 0
    with conn.cursor() as cur:
        for row in records.to_dicts():
            row_hash = _row_hash(row)
            values = (run_id, row_hash, *(row[c] for c in columns))
            cur.execute(insert_sql, values)
            if cur.rowcount == 1:
                inserted += 1
            else:
                skipped += 1
    return inserted, skipped


def _load_dead_letters(
    conn: psycopg.Connection[Any],
    connector: str,
    run_id: uuid.UUID,
    source_file: str,
    dead_letters: Sequence[DeadLetterLike],
) -> int:
    if not dead_letters:
        return 0
    with conn.cursor() as cur:
        for dl in dead_letters:
            raw_fragment = (
                dl.raw_row
                if isinstance(dl.raw_row, str)
                else json.dumps(dl.raw_row, sort_keys=True)
            )
            cur.execute(
                "INSERT INTO dead_letters "
                "(run_id, connector, source_file, row_number, raw_fragment, reason) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                (run_id, connector, source_file, dl.row_number, raw_fragment, dl.reason),
            )
    return len(dead_letters)


def _write_parquet(
    processed_dir: Path, connector: str, run_id: uuid.UUID, records: pl.DataFrame
) -> Path | None:
    """Write one Parquet file per run at
    <processed_dir>/<connector>/<run_id>.parquet — one file per ingestion
    batch, not a single mutable file, since Parquet has no efficient
    in-place append. Downstream consumers glob every file under a
    connector's directory to reconstruct full history. Returns the written
    path, or None if there were zero records to write.

    Runs strictly after the Postgres transaction commits (see
    load_parse_result): if this fails (e.g. disk full), Postgres has
    already durably recorded the run as successful. This is a deliberate
    tradeoff, not an oversight — Postgres is the lineage source of truth;
    Parquet is a derived bulk-data copy that can be regenerated from
    Postgres if it's ever lost.
    """
    if records.height == 0:
        return None
    out_dir = processed_dir / connector
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{run_id}.parquet"
    records.write_parquet(out_path)
    return out_path


def load_parse_result(
    conn: psycopg.Connection[Any],
    connector: str,
    result: ParseResultLike,
    settings: Settings | None = None,
) -> LoadSummary:
    """Load one connector's ParseResult into Postgres (records + dead
    letters) and Parquet (bulk copy of records), under one run_id.

    Two-phase transaction, so a crash mid-load still leaves a durable audit
    trail instead of the run vanishing: the ingestion_runs row is inserted
    and committed as 'running' *before* any record is loaded. Records and
    dead letters are then loaded in a second transaction that, on success,
    also marks the run 'success' with final counts — atomically. On any
    exception, that second transaction rolls back (no partial records
    committed for this file) and the run is marked 'failed' in a fresh,
    separate transaction, so the failure is queryable, not silent.

    Idempotent (task 3.3): records are upserted on (source_file, row_hash);
    a row identical in content to one already loaded for this source_file
    is skipped, not duplicated or errored. Re-running this function on an
    unchanged ParseResult for the same source_file loads zero new rows.
    """
    if connector not in _CONNECTOR_TABLES:
        raise ValueError(f"unknown connector: {connector!r}")
    table, columns = _CONNECTOR_TABLES[connector]
    settings = settings or Settings()

    run_id = uuid.uuid4()
    started_at = datetime.now(UTC)
    log = logger.bind(run_id=str(run_id), source_file=result.source_file, connector=connector)

    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO ingestion_runs (run_id, connector, source_file, started_at, status) "
            "VALUES (%s, %s, %s, %s, 'running')",
            (run_id, connector, result.source_file, started_at),
        )
    conn.commit()
    log.info("ingestion_run_started")

    try:
        records_loaded, records_skipped = _load_records(
            conn, table, columns, run_id, result.records
        )
        dead_letter_count = _load_dead_letters(
            conn, connector, run_id, result.source_file, result.dead_letters
        )
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE ingestion_runs SET status = 'success', finished_at = %s, "
                "records_loaded = %s, dead_letter_count = %s WHERE run_id = %s",
                (datetime.now(UTC), records_loaded, dead_letter_count, run_id),
            )
        conn.commit()
    except Exception:
        conn.rollback()
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE ingestion_runs SET status = 'failed', finished_at = %s WHERE run_id = %s",
                (datetime.now(UTC), run_id),
            )
        conn.commit()
        log.error("ingestion_run_failed")
        raise

    log.info(
        "ingestion_run_succeeded",
        records_loaded=records_loaded,
        records_skipped_duplicate=records_skipped,
        dead_letter_count=dead_letter_count,
    )

    parquet_path = _write_parquet(settings.processed_data_dir, connector, run_id, result.records)

    return LoadSummary(
        run_id=run_id,
        connector=connector,
        source_file=result.source_file,
        records_loaded=records_loaded,
        records_skipped_duplicate=records_skipped,
        dead_letter_count=dead_letter_count,
        parquet_path=parquet_path,
    )
