"""Plate-reader CSV parser.

Parses plate-reader CSV exports into harmonized records.

Input format assumptions:
    - CSV with a header row containing at minimum: well_id, absorbance,
      wavelength, timestamp.
    - Optional columns: operator, method, run_date, instrument.
    - One row per well measurement.
    - Timestamps in ISO 8601 (e.g. "2026-08-23T14:30:00").
    - Absorbance is a numeric value (float).
    - Wavelength is a numeric value (float, in nm).

Malformed input behavior:
    - Rows with missing required fields, non-numeric absorbance/wavelength,
      or unparseable timestamps are routed to a dead-letter list with the
      reason. They do not crash the batch.
    - An empty file (header only or zero bytes) yields zero records and
      zero dead-letter entries.
    - Duplicate well IDs are kept (both rows are valid); the duplicate is
      flagged in the dead-letter list for downstream review but the records
      are still emitted.

Fields extracted:
    - instrument: from the "instrument" column, defaults to "plate_reader"
    - run_date: from the "run_date" column or derived from timestamp date
    - operator: from the "operator" column, defaults to "unknown" if absent
    - method: from the "method" column, defaults to "unknown" if absent
    - well_id, absorbance, wavelength, timestamp: per-row measurement data
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

import polars as pl

from connectors.plate_reader.schema_map import DEFAULTS

TRANSFORM_VERSION_ENV: Final[str] = "TRANSFORM_VERSION"
DEFAULT_TRANSFORM_VERSION: Final[str] = "1"

REQUIRED_COLUMNS: Final[frozenset[str]] = frozenset(
    {"well_id", "absorbance", "wavelength", "timestamp"}
)


@dataclass(frozen=True, slots=True)
class DeadLetter:
    """A row that could not be parsed, with the reason why."""

    row_number: int
    raw_row: dict[str, str]
    reason: str


@dataclass(frozen=True, slots=True)
class ParseResult:
    """Result of parsing a plate-reader CSV file."""

    records: pl.DataFrame
    dead_letters: list[DeadLetter] = field(default_factory=list)
    source_file: str = ""


def _parse_timestamp(value: str) -> datetime | None:
    """Parse an ISO 8601 timestamp string.

    Returns the parsed datetime, or None if the string is not valid ISO 8601.
    """
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _cell_str(value: object) -> str:
    """Convert a Polars cell value to a stripped string.

    Polars represents empty CSV fields as None; this normalises that to "".
    """
    if value is None:
        return ""
    return str(value).strip()


def _transform_version() -> str:
    """Read TRANSFORM_VERSION from the environment, defaulting to "1"."""
    return os.environ.get(TRANSFORM_VERSION_ENV, DEFAULT_TRANSFORM_VERSION)


def _ingested_at() -> str:
    """Return the current UTC timestamp in ISO 8601 format."""
    return datetime.now(UTC).isoformat()


def parse_plate_reader_csv(path: Path) -> ParseResult:
    """Parse a plate-reader CSV file into harmonized records.

    Args:
        path: Path to the CSV file.

    Returns:
        ParseResult with a DataFrame of valid records and a list of
        dead-letter entries for malformed rows.

    Raises:
        FileNotFoundError: If the file does not exist.
        ValueError: If the file is missing required columns.
    """
    if not path.exists():
        raise FileNotFoundError(f"Plate reader CSV not found: {path}")

    try:
        df = pl.read_csv(path, infer_schema_length=0, truncate_ragged_lines=True)
    except pl.exceptions.NoDataError:
        return ParseResult(records=pl.DataFrame(), source_file=str(path))

    missing = REQUIRED_COLUMNS - set(df.columns)
    if missing:
        raise ValueError(f"Plate reader CSV missing required columns: {sorted(missing)}")

    records: list[dict[str, object]] = []
    dead_letters: list[DeadLetter] = []
    seen_well_ids: dict[str, int] = {}
    transform_version = _transform_version()
    ingested_at = _ingested_at()

    for row_num, row in enumerate(df.iter_rows(named=True), start=2):
        raw_row = {k: _cell_str(v) for k, v in row.items()}

        well_id = _cell_str(row.get("well_id"))
        if not well_id:
            dead_letters.append(DeadLetter(row_num, raw_row, "missing well_id"))
            continue

        absorbance_raw = _cell_str(row.get("absorbance"))
        try:
            absorbance = float(absorbance_raw)
        except ValueError:
            dead_letters.append(
                DeadLetter(row_num, raw_row, f"non-numeric absorbance: {absorbance_raw!r}")
            )
            continue

        wavelength_raw = _cell_str(row.get("wavelength"))
        try:
            wavelength = float(wavelength_raw)
        except ValueError:
            dead_letters.append(
                DeadLetter(row_num, raw_row, f"non-numeric wavelength: {wavelength_raw!r}")
            )
            continue

        timestamp_raw = _cell_str(row.get("timestamp"))
        ts = _parse_timestamp(timestamp_raw)
        if ts is None:
            dead_letters.append(
                DeadLetter(row_num, raw_row, f"malformed timestamp: {timestamp_raw!r}")
            )
            continue

        if well_id in seen_well_ids:
            dead_letters.append(
                DeadLetter(
                    row_num,
                    raw_row,
                    f"duplicate well_id {well_id!r} (first seen at row {seen_well_ids[well_id]})",
                )
            )
        else:
            seen_well_ids[well_id] = row_num

        run_date = _cell_str(row.get("run_date")) or ts.date().isoformat()

        operator = _cell_str(row.get("operator")) or DEFAULTS["operator"]
        method = _cell_str(row.get("method")) or DEFAULTS["method"]
        instrument = _cell_str(row.get("instrument")) or DEFAULTS["instrument"]

        records.append(
            {
                "instrument": instrument,
                "run_date": run_date,
                "operator": operator,
                "method": method,
                "well_id": well_id,
                "absorbance": absorbance,
                "wavelength": wavelength,
                "timestamp": timestamp_raw,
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
                "well_id": pl.Series([], dtype=pl.Utf8),
                "absorbance": pl.Series([], dtype=pl.Float64),
                "wavelength": pl.Series([], dtype=pl.Float64),
                "timestamp": pl.Series([], dtype=pl.Utf8),
                "source_file": pl.Series([], dtype=pl.Utf8),
                "transform_version": pl.Series([], dtype=pl.Utf8),
                "ingested_at": pl.Series([], dtype=pl.Utf8),
            }
        )

    return ParseResult(records=result_df, dead_letters=dead_letters, source_file=str(path))
