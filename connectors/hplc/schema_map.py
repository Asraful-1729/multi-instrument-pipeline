"""Field mapping from HPLC report columns to harmonized record fields.

This module defines the explicit mapping between raw HPLC report column
names and the harmonized record schema. It is the single source of truth
for how HPLC data is transformed; no inline dict literals are used in the
parser for this purpose.

Mapping choices:
    - operator defaults to "unknown" (not null) because downstream queries
      assume non-null operator values for grouping.
    - method defaults to "unknown" for the same reason.
    - instrument defaults to "hplc" when the header does not specify a
      model, so records are always attributable to an instrument.
    - run_date is taken from the "Date" header line if present, otherwise
      derived from the report file's modification timestamp.
    - HPLC reports are fixed-width text with vendor header/footer noise;
      the parser locates the data table by finding the header row that
      contains the required column names.
"""

from __future__ import annotations

from typing import Final

# Required column names that must appear in the HPLC data-table header.
# The parser locates the table by finding a line containing all of these.
REQUIRED_COLUMNS: Final[frozenset[str]] = frozenset(
    {"Peak", "RetTime", "Area", "Area%", "Height"}
)

# Raw HPLC report column -> harmonized field name.
FIELD_MAP: Final[dict[str, str]] = {
    "Peak": "peak_number",
    "RetTime": "retention_time",
    "Area": "area",
    "Area%": "area_percent",
    "Height": "height",
}

# Defaults applied when a header field is absent or empty.
DEFAULTS: Final[dict[str, str]] = {
    "operator": "unknown",
    "method": "unknown",
    "instrument": "hplc",
}
