"""Field mapping from qPCR CSV columns to harmonized record fields.

This module defines the explicit mapping between raw qPCR CSV column
names and the harmonized record schema. It is the single source of truth
for how qPCR data is transformed; no inline dict literals are used in the
parser for this purpose.

Mapping choices:
    - operator defaults to "unknown" (not null) because downstream queries
      assume non-null operator values for grouping.
    - method defaults to "unknown" for the same reason.
    - instrument defaults to "qpcr" when the column is absent or empty,
      so records are always attributable to an instrument.
    - run_date is taken from the "run_date" column if present, otherwise
      derived from the date portion of the row timestamp.
    - Ct value may be empty (no amplification detected); such rows are
      valid and carry a null Ct in the harmonized record.
"""

from __future__ import annotations

from typing import Final

# Required column names that must appear in the qPCR CSV header.
REQUIRED_COLUMNS: Final[frozenset[str]] = frozenset(
    {"sample_id", "ct", "target"}
)

# Raw qPCR CSV column -> harmonized field name.
FIELD_MAP: Final[dict[str, str]] = {
    "sample_id": "sample_id",
    "ct": "ct_value",
    "target": "target",
    "operator": "operator",
    "method": "method",
    "instrument": "instrument",
    "run_date": "run_date",
    "well_position": "well_position",
}

# Defaults applied when a column is absent or empty.
DEFAULTS: Final[dict[str, str]] = {
    "operator": "unknown",
    "method": "unknown",
    "instrument": "qpcr",
}
