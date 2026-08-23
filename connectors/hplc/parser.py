"""HPLC report parser.

Parses HPLC fixed-width text reports into harmonized records.

Input format assumptions:
    - Plain-text file with vendor-specific header lines before the data
      table and footer lines after it.
    - The data table is delimited by a header row containing at minimum:
      Peak, RetTime, Area, Area%, Height.
    - Data rows follow the header row, one peak per line, with fields
      separated by whitespace (fixed-width or variable-width).
    - Header metadata lines (before the data table) may include:
      "Date: YYYY-MM-DD", "Operator: <name>", "Method: <name>",
      "Instrument: <model>".
    - Retention time is in minutes (float).
    - Area and Height are numeric (float).
    - Area% is a percentage (float, 0-100).

Malformed input behavior:
    - A truncated report (data table header present but zero data rows)
      yields zero records and a dead-letter entry explaining the truncation.
    - A report with no recognizable data-table header raises ValueError.
    - Rows with non-numeric RetTime/Area/Height/Area% are routed to the
      dead-letter list with the reason. They do not crash the batch.
    - An empty file (zero bytes) raises ValueError.
    - Missing header metadata (Date, Operator, etc.) falls back to
      defaults; run_date is derived from the file mtime when no Date line
      is present.

Fields extracted:
    - instrument: from the "Instrument:" header line, defaults to "hplc"
    - run_date: from the "Date:" header line, or file mtime if absent
    - operator: from the "Operator:" header line, defaults to "unknown"
    - method: from the "Method:" header line, defaults to "unknown"
    - peak_number, retention_time, area, area_percent, height: per-row
      peak data
    - source_file, transform_version, ingested_at: lineage fields
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

import polars as pl

from connectors.hplc.schema_map import DEFAULTS, REQUIRED_COLUMNS

TRANSFORM_VERSION_ENV: Final[str] = "TRANSFORM_VERSION"
DEFAULT_TRANSFORM_VERSION: Final[str] = "1"

# Regex for header metadata lines like "Date: 2026-08-23" or "Operator: jsmith".
_METADATA_RE: Final[re.Pattern[str]] = re.compile(
    r"^(Date|Operator|Method|Instrument)\s*:\s*(.+)$",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class DeadLetter:
    """A row that could not be parsed, with the reason why."""

    row_number: int
    raw_row: str
    reason: str


@dataclass(frozen=True, slots=True)
class ParseResult:
    """Result of parsing an HPLC report file."""

    records: pl.DataFrame
    dead_letters: list[DeadLetter] = field(default_factory=list)
    source_file: str = ""


def _transform_version() -> str:
    """Read TRANSFORM_VERSION from the environment, defaulting to "1"."""
    return os.environ.get(TRANSFORM_VERSION_ENV, DEFAULT_TRANSFORM_VERSION)


def _ingested_at() -> str:
    """Return the current UTC timestamp in ISO 8601 format."""
    return datetime.now(UTC).isoformat()


def _extract_metadata(lines: list[str]) -> dict[str, str]:
    """Extract Date/Operator/Method/Instrument from header lines.

    Scans all lines for "Key: Value" patterns. The first occurrence of
    each key wins. Returns a dict with lowercase keys.
    """
    meta: dict[str, str] = {}
    for line in lines:
        m = _METADATA_RE.match(line.strip())
        if m:
            key = m.group(1).lower()
            if key not in meta:
                meta[key] = m.group(2).strip()
    return meta


def _find_table_header(lines: list[str]) -> tuple[int, list[str]]:
    """Find the data-table header row and its column tokens.

    The header row is the first line that contains all required column
    names as whitespace-delimited tokens. Returns (index, tokens) or
    (-1, []) if not found. The tokens list preserves column order so the
    parser is agnostic to column arrangement.
    """
    for i, line in enumerate(lines):
        tokens = line.split()
        if REQUIRED_COLUMNS.issubset(tokens):
            return i, tokens
    return -1, []


def _parse_float(value: str) -> float | None:
    """Parse a string as float; return None on failure."""
    try:
        return float(value)
    except ValueError:
        return None


def _is_numeric(value: str) -> bool:
    """Return True if *value* can be parsed as a finite float."""
    try:
        float(value)
        return True
    except ValueError:
        return False


def parse_hplc_report(path: Path) -> ParseResult:
    """Parse an HPLC fixed-width report file into harmonized records.

    Args:
        path: Path to the HPLC report text file.

    Returns:
        ParseResult with a DataFrame of valid peak records and a list of
        dead-letter entries for malformed rows.

    Raises:
        FileNotFoundError: If the file does not exist.
        ValueError: If the file is empty or contains no recognizable
            data-table header.
    """
    if not path.exists():
        raise FileNotFoundError(f"HPLC report not found: {path}")

    text = path.read_text(encoding="utf-8")
    if not text.strip():
        raise ValueError(f"HPLC report is empty: {path}")

    lines = text.splitlines()

    # Locate the data-table header.
    header_idx, header_tokens = _find_table_header(lines)
    if header_idx == -1:
        raise ValueError(
            f"HPLC report has no recognizable data-table header "
            f"(required columns: {sorted(REQUIRED_COLUMNS)})"
        )

    # Build a column-name -> position map so the parser is agnostic to
    # the order columns appear in the report.
    col_index: dict[str, int] = {}
    for pos, token in enumerate(header_tokens):
        if token in REQUIRED_COLUMNS and token not in col_index:
            col_index[token] = pos

    # Extract metadata from all lines before the data table.
    meta = _extract_metadata(lines[:header_idx])

    # Determine run_date: from header "Date:" line, or file mtime.
    run_date = meta.get("date", "")
    if not run_date:
        mtime = datetime.fromtimestamp(path.stat().st_mtime, tz=UTC)
        run_date = mtime.date().isoformat()

    operator = meta.get("operator", "") or DEFAULTS["operator"]
    method = meta.get("method", "") or DEFAULTS["method"]
    instrument = meta.get("instrument", "") or DEFAULTS["instrument"]

    transform_version = _transform_version()
    ingested_at = _ingested_at()

    # Parse data rows after the header.
    records: list[dict[str, object]] = []
    dead_letters: list[DeadLetter] = []

    # Determine the minimum number of tokens a data row needs.
    max_col = max(col_index.values()) + 1

    for row_num, line in enumerate(lines[header_idx + 1:], start=header_idx + 2):
        stripped = line.strip()
        if not stripped:
            continue

        tokens = stripped.split()

        # Footer detection: a line with any non-numeric token (other than
        # the peak-number column) is vendor footer text, not a data row.
        # This avoids dead-lettering "Total: 3 peaks" / "End of Report".
        numeric_count = sum(1 for t in tokens if _is_numeric(t))
        if numeric_count < max_col - 1:
            if records:
                break
            continue

        if len(tokens) < max_col:
            dead_letters.append(
                DeadLetter(row_num, stripped, f"too few fields ({len(tokens)})")
            )
            continue

        peak_raw = tokens[col_index["Peak"]]
        ret_time_raw = tokens[col_index["RetTime"]]
        area_raw = tokens[col_index["Area"]]
        area_pct_raw = tokens[col_index["Area%"]]
        height_raw = tokens[col_index["Height"]]

        ret_time = _parse_float(ret_time_raw)
        if ret_time is None:
            dead_letters.append(
                DeadLetter(row_num, stripped, f"non-numeric RetTime: {ret_time_raw!r}")
            )
            continue

        area = _parse_float(area_raw)
        if area is None:
            dead_letters.append(
                DeadLetter(row_num, stripped, f"non-numeric Area: {area_raw!r}")
            )
            continue

        area_pct = _parse_float(area_pct_raw)
        if area_pct is None:
            dead_letters.append(
                DeadLetter(row_num, stripped, f"non-numeric Area%: {area_pct_raw!r}")
            )
            continue

        height = _parse_float(height_raw)
        if height is None:
            dead_letters.append(
                DeadLetter(row_num, stripped, f"non-numeric Height: {height_raw!r}")
            )
            continue

        records.append(
            {
                "instrument": instrument,
                "run_date": run_date,
                "operator": operator,
                "method": method,
                "peak_number": peak_raw,
                "retention_time": ret_time,
                "area": area,
                "area_percent": area_pct,
                "height": height,
                "source_file": str(path),
                "transform_version": transform_version,
                "ingested_at": ingested_at,
            }
        )

    if not records:
        dead_letters.append(
            DeadLetter(
                header_idx + 1,
                "",
                "truncated report: data-table header present but zero data rows",
            )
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
                "peak_number": pl.Series([], dtype=pl.Utf8),
                "retention_time": pl.Series([], dtype=pl.Float64),
                "area": pl.Series([], dtype=pl.Float64),
                "area_percent": pl.Series([], dtype=pl.Float64),
                "height": pl.Series([], dtype=pl.Float64),
                "source_file": pl.Series([], dtype=pl.Utf8),
                "transform_version": pl.Series([], dtype=pl.Utf8),
                "ingested_at": pl.Series([], dtype=pl.Utf8),
            }
        )

    return ParseResult(records=result_df, dead_letters=dead_letters, source_file=str(path))
