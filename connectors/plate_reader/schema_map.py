"""Field mapping from plate-reader CSV columns to harmonized record fields.

This module defines the explicit mapping between raw CSV column names and
the harmonized record schema. It is the single source of truth for how
plate-reader data is transformed; no inline dict literals are used in the
parser for this purpose.

Mapping choices:
    - operator defaults to "unknown" (not null) because downstream queries
      assume non-null operator values for grouping.
    - method defaults to "unknown" for the same reason.
    - instrument defaults to "plate_reader" when the column is absent or
      empty, so records are always attributable to an instrument.
    - run_date is taken from the "run_date" column if present, otherwise
      derived from the date portion of the row timestamp.
"""

from __future__ import annotations

from typing import Final

# Raw CSV column -> harmonized field name.
# Columns not listed here are either derived (run_date, source_file) or
# ignored.
FIELD_MAP: Final[dict[str, str]] = {
    "well_id": "well_id",
    "absorbance": "absorbance",
    "wavelength": "wavelength",
    "timestamp": "timestamp",
    "operator": "operator",
    "method": "method",
    "instrument": "instrument",
    "run_date": "run_date",
}

# Defaults applied when a column is absent or empty.
DEFAULTS: Final[dict[str, str]] = {
    "operator": "unknown",
    "method": "unknown",
    "instrument": "plate_reader",
}
