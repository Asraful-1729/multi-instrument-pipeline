"""qPCR CSV parser.

Parses qPCR CSV exports into harmonized records.

Input format assumptions:
    - CSV with a header row containing at minimum: sample_id, ct, target.
    - Optional columns: operator, method, run_date, instrument,
      well_position, timestamp.
    - One row per sample/target measurement.
    - Ct (cycle threshold) is a numeric value (float). An empty Ct field
      indicates no amplification was detected; the row is still valid and
      the Ct value is stored as null.
    - Target is a gene/probe name (string).
    - well_position is a plate well label (e.g. "A1", "B3") when present.

Malformed input behavior:
    - Rows with missing sample_id or target are routed to the dead-letter
      list with the reason. They do not crash the batch.
    - Rows with a non-numeric, non-empty Ct value are routed to the
      dead-letter list.
    - An empty file (zero bytes) or a header-only file yields zero records
      and zero dead-letter entries.
    - Plate-layout mismatch: if the CSV contains a well_position column
      and a row's well_position is empty while sample_id is present, the
      row is flagged in the dead-letter list for downstream review but the
      record is still emitted.
    - Missing required columns in the header raises ValueError.

Fields extracted:
    - instrument: from the "instrument" column, defaults to "qpcr"
    - run_date: from the "run_date" column, or derived from timestamp date
    - operator: from the "operator" column, defaults to "unknown"
    - method: from the "method" column, defaults to "unknown"
    - sample_id, ct_value, target: per-row measurement data
    - well_position: plate well label when present, empty string otherwise
    - source_file, transform_version, ingested_at: lineage fields
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

import polars as pl

from connectors.qpcr.schema_map import DEFAULTS, REQUIRED_COLUMNS

TRANSFORM_VERSION_ENV: Final[str] = "TRANSFORM_VERSION"
DEFAULT_TRANSFORM_VERSION: Final[str] = "1"


@dataclass(frozen=True, slots=True)
class DeadLetter:
    """A row that could not be parsed, with the reason why."""

    row_number: int
    raw_row: dict[str, str]
    reason: str


@dataclass(frozen=True, slots=True)
class ParseResult:
    """Result of parsing a qPCR CSV file."""

    records: pl.DataFrame
    dead_letters: list[DeadLetter] = field(default_factory=list)
    source_file: str = ""


def _cell_str(value: object) -> str:
    """Convert a Polars cell value to a stripped string.

    Polars represents empty CSV fields as None; this normalises that to "".
    """
    if value is None:
        return ""
    return str(value).strip()


def _parse_ct(value: str) -> float | None:
    """Parse a Ct value string.

    Returns the parsed float, or None if the string is empty (no
    amplification). Raises ValueError if the string is non-empty but not
    a valid float.
    """
    if not value:
        return None
    return float(value)


def _transform_version() -> str:
    """Read TRANSFORM_VERSION from the environment, defaulting to "1"."""
    return os.environ.get(TRANSFORM_VERSION_ENV, DEFAULT_TRANSFORM_VERSION)


def _ingested_at() -> str:
    """Return the current UTC timestamp in ISO 8601 format."""
    return datetime.now(UTC).isoformat()


def _parse_timestamp(value: str) -> datetime | None:
    """Parse an ISO 8601 timestamp string.

    Returns the parsed datetime, or None if the string is not valid ISO 8601.
    """
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def parse_qpcr_csv(path: Path) -> ParseResult:
    """Parse a qPCR CSV file into harmonized records.

    Args:
        path: Path to the qPCR CSV file.

    Returns:
        ParseResult with a DataFrame of valid records and a list of
        dead-letter entries for malformed rows.

    Raises:
        FileNotFoundError: If the file does not exist.
        ValueError: If the file is missing required columns.
    """
    if not path.exists():
        raise FileNotFoundError(f"qPCR CSV not found: {path}")

    try:
        df = pl.read_csv(path, infer_schema_length=0, truncate_ragged_lines=True)
    except pl.exceptions.NoDataError:
        return ParseResult(records=pl.DataFrame(), source_file=str(path))

    missing = REQUIRED_COLUMNS - set(df.columns)
    if missing:
        raise ValueError(f"qPCR CSV missing required columns: {sorted(missing)}")

    has_well_position = "well_position" in df.columns
    has_timestamp = "timestamp" in df.columns

    records: list[dict[str, object]] = []
    dead_letters: list[DeadLetter] = []
    transform_version = _transform_version()
    ingested_at = _ingested_at()

    for row_num, row in enumerate(df.iter_rows(named=True), start=2):
        raw_row = {k: _cell_str(v) for k, v in row.items()}

        sample_id = _cell_str(row.get("sample_id"))
        if not sample_id:
            dead_letters.append(DeadLetter(row_num, raw_row, "missing sample_id"))
            continue

        target = _cell_str(row.get("target"))
        if not target:
            dead_letters.append(DeadLetter(row_num, raw_row, "missing target"))
            continue

        ct_raw = _cell_str(row.get("ct"))
        try:
            ct_value = _parse_ct(ct_raw)
        except ValueError:
            dead_letters.append(
                DeadLetter(row_num, raw_row, f"non-numeric ct: {ct_raw!r}")
            )
            continue

        well_position = _cell_str(row.get("well_position")) if has_well_position else ""

        if has_well_position and not well_position:
            dead_letters.append(
                DeadLetter(
                    row_num,
                    raw_row,
                    f"plate-layout mismatch: sample_id {sample_id!r} has no well_position",
                )
            )

        run_date = _cell_str(row.get("run_date"))
        if not run_date and has_timestamp:
            ts = _parse_timestamp(_cell_str(row.get("timestamp")))
            if ts is not None:
                run_date = ts.date().isoformat()
        if not run_date:
            mtime = datetime.fromtimestamp(path.stat().st_mtime, tz=UTC)
            run_date = mtime.date().isoformat()

        operator = _cell_str(row.get("operator")) or DEFAULTS["operator"]
        method = _cell_str(row.get("method")) or DEFAULTS["method"]
        instrument = _cell_str(row.get("instrument")) or DEFAULTS["instrument"]

        records.append(
            {
                "instrument": instrument,
                "run_date": run_date,
                "operator": operator,
                "method": method,
                "sample_id": sample_id,
                "ct_value": ct_value,
                "target": target,
                "well_position": well_position,
                "source_file": str(path),
                "transform_version": transform_version,
                "ingested_at": ingested_at,
            }
        )

    if records:
        result_df = pl.DataFrame(records)
    else:
        result_df = pl.DataFrame(
            {
                "instrument": pl.Series([], dtype=pl.Utf8),
                "run_date": pl.Series([], dtype=pl.Utf8),
                "operator": pl.Series([], dtype=pl.Utf8),
                "method": pl.Series([], dtype=pl.Utf8),
                "sample_id": pl.Series([], dtype=pl.Utf8),
                "ct_value": pl.Series([], dtype=pl.Float64),
                "target": pl.Series([], dtype=pl.Utf8),
                "well_position": pl.Series([], dtype=pl.Utf8),
                "source_file": pl.Series([], dtype=pl.Utf8),
                "transform_version": pl.Series([], dtype=pl.Utf8),
                "ingested_at": pl.Series([], dtype=pl.Utf8),
            }
        )

    return ParseResult(records=result_df, dead_letters=dead_letters, source_file=str(path))
