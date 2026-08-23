"""Flow cytometry (FCS-style) export parser.

Parses FCS-style text exports into harmonized records.

Input format assumptions:
    - Plain-text file with a channel metadata block followed by an
      event-data table.
    - The channel metadata block is delimited by a "## Channels" marker
      line. Each subsequent "Channel: <name>" line defines a channel.
      Optional per-channel attributes ("  <key>: <value>") follow each
      Channel line until the next Channel line or the data-table header.
    - The event-data table is delimited by a header row containing at
      minimum: Event, FSC-A, SSC-A, FITC-A.
    - Data rows follow the header row, one event per line, with fields
      separated by whitespace.
    - Header metadata lines (before the channel block) may include:
      "Date: YYYY-MM-DD", "Operator: <name>", "Method: <name>",
      "Instrument: <model>".
    - FSC-A, SSC-A, FITC-A are numeric (float) fluorescence intensities.

Malformed input behavior:
    - A file with no recognizable event-data table header raises ValueError.
    - A file with no "## Channels" marker yields an empty channel
      metadata list (the block is optional).
    - Rows with non-numeric FSC-A/SSC-A/FITC-A are routed to the
      dead-letter list with the reason. They do not crash the batch.
    - An empty file (zero bytes) raises ValueError.
    - Missing header metadata (Date, Operator, etc.) falls back to
      defaults; run_date is derived from the file mtime when no Date line
      is present.

Fields extracted:
    - instrument: from the "Instrument:" header line, defaults to
      "flow_cytometer"
    - run_date: from the "Date:" header line, or file mtime if absent
    - operator: from the "Operator:" header line, defaults to "unknown"
    - method: from the "Method:" header line, defaults to "unknown"
    - event_number, fsc_a, ssc_a, fitc_a: per-row event data
    - channel metadata: list of dicts with channel name and attributes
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

from connectors.flow_cytometry.schema_map import DEFAULTS, REQUIRED_COLUMNS

TRANSFORM_VERSION_ENV: Final[str] = "TRANSFORM_VERSION"
DEFAULT_TRANSFORM_VERSION: Final[str] = "1"

# Regex for header metadata lines like "Date: 2026-08-23" or "Operator: jsmith".
_METADATA_RE: Final[re.Pattern[str]] = re.compile(
    r"^(Date|Operator|Method|Instrument)\s*:\s*(.+)$",
    re.IGNORECASE,
)

# Marker line that begins the channel metadata block.
_CHANNELS_MARKER: Final[str] = "## Channels"

# Regex for a channel definition line: "Channel: <name>".
_CHANNEL_RE: Final[re.Pattern[str]] = re.compile(
    r"^Channel\s*:\s*(.+)$",
    re.IGNORECASE,
)

# Regex for a channel attribute line: "  <key>: <value>" (indented).
_CHANNEL_ATTR_RE: Final[re.Pattern[str]] = re.compile(
    r"^\s+(\w+)\s*:\s*(.+)$",
)


@dataclass(frozen=True, slots=True)
class DeadLetter:
    """A row that could not be parsed, with the reason why."""

    row_number: int
    raw_row: str
    reason: str


@dataclass(frozen=True, slots=True)
class ParseResult:
    """Result of parsing an FCS-style export file."""

    records: pl.DataFrame
    dead_letters: list[DeadLetter] = field(default_factory=list)
    channels: list[dict[str, str]] = field(default_factory=list)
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


def _parse_channels(lines: list[str]) -> list[dict[str, str]]:
    """Parse the channel metadata block.

    Scans for the "## Channels" marker. After the marker, each
    "Channel: <name>" line starts a new channel dict. Indented
    "<key>: <value>" lines add attributes to the current channel.
    Parsing stops at the first line that is neither a channel line,
    an attribute line, nor blank.

    Returns a list of dicts, each with a "name" key plus any
    attributes found. Returns an empty list if the marker is absent.
    """
    channels: list[dict[str, str]] = []
    in_block = False
    current: dict[str, str] | None = None

    for line in lines:
        stripped = line.strip()
        if not in_block:
            if stripped == _CHANNELS_MARKER:
                in_block = True
            continue

        if not stripped:
            continue

        ch_match = _CHANNEL_RE.match(stripped)
        if ch_match:
            if current is not None:
                channels.append(current)
            current = {"name": ch_match.group(1).strip()}
            continue

        attr_match = _CHANNEL_ATTR_RE.match(line)
        if attr_match and current is not None:
            current[attr_match.group(1).lower()] = attr_match.group(2).strip()
            continue

        # First non-channel, non-attr, non-blank line ends the block.
        if current is not None:
            channels.append(current)
        break

    if current is not None:
        channels.append(current)

    return channels


def _find_table_header(lines: list[str]) -> tuple[int, list[str]]:
    """Find the event-data table header row and its column tokens.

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


def parse_flow_cytometry_export(path: Path) -> ParseResult:
    """Parse an FCS-style text export into harmonized records.

    Args:
        path: Path to the FCS-style export text file.

    Returns:
        ParseResult with a DataFrame of valid event records, a list of
        channel metadata dicts, and a list of dead-letter entries for
        malformed rows.

    Raises:
        FileNotFoundError: If the file does not exist.
        ValueError: If the file is empty or contains no recognizable
            event-data table header.
    """
    if not path.exists():
        raise FileNotFoundError(f"FCS export not found: {path}")

    text = path.read_text(encoding="utf-8")
    if not text.strip():
        raise ValueError(f"FCS export is empty: {path}")

    lines = text.splitlines()

    # Locate the event-data table header.
    header_idx, header_tokens = _find_table_header(lines)
    if header_idx == -1:
        raise ValueError(
            f"FCS export has no recognizable event-data table header "
            f"(required columns: {sorted(REQUIRED_COLUMNS)})"
        )

    # Build a column-name -> position map so the parser is agnostic to
    # the order columns appear in the export.
    col_index: dict[str, int] = {}
    for pos, token in enumerate(header_tokens):
        if token in REQUIRED_COLUMNS and token not in col_index:
            col_index[token] = pos

    # Extract metadata from all lines before the data table.
    meta = _extract_metadata(lines[:header_idx])

    # Parse channel metadata from the channel block (if present).
    channels = _parse_channels(lines[:header_idx])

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
        # the event-number column) is vendor footer text, not a data row.
        # This avoids dead-lettering "Total: 500 events" / "End of Export".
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

        fsc_raw = tokens[col_index["FSC-A"]]
        ssc_raw = tokens[col_index["SSC-A"]]
        fitc_raw = tokens[col_index["FITC-A"]]

        fsc_a = _parse_float(fsc_raw)
        if fsc_a is None:
            dead_letters.append(
                DeadLetter(row_num, stripped, f"non-numeric FSC-A: {fsc_raw!r}")
            )
            continue

        ssc_a = _parse_float(ssc_raw)
        if ssc_a is None:
            dead_letters.append(
                DeadLetter(row_num, stripped, f"non-numeric SSC-A: {ssc_raw!r}")
            )
            continue

        fitc_a = _parse_float(fitc_raw)
        if fitc_a is None:
            dead_letters.append(
                DeadLetter(row_num, stripped, f"non-numeric FITC-A: {fitc_raw!r}")
            )
            continue

        records.append(
            {
                "instrument": instrument,
                "run_date": run_date,
                "operator": operator,
                "method": method,
                "event_number": tokens[col_index["Event"]],
                "fsc_a": fsc_a,
                "ssc_a": ssc_a,
                "fitc_a": fitc_a,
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
                "truncated export: event-data table header present but zero data rows",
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
                "event_number": pl.Series([], dtype=pl.Utf8),
                "fsc_a": pl.Series([], dtype=pl.Float64),
                "ssc_a": pl.Series([], dtype=pl.Float64),
                "fitc_a": pl.Series([], dtype=pl.Float64),
                "source_file": pl.Series([], dtype=pl.Utf8),
                "transform_version": pl.Series([], dtype=pl.Utf8),
                "ingested_at": pl.Series([], dtype=pl.Utf8),
            }
        )

    return ParseResult(
        records=result_df,
        dead_letters=dead_letters,
        channels=channels,
        source_file=str(path),
    )
