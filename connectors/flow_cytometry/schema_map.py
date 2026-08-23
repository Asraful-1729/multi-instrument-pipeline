"""Field mapping and defaults for the flow cytometry (FCS-style) connector.

Maps raw FCS-style export column names to harmonized record field names
and provides fallback defaults for metadata fields that may be absent
from the source file.
"""

from typing import Final

# Column names that must appear in the event-data table header.
# The parser locates the data table by finding a row containing all of
# these as whitespace-delimited tokens.
REQUIRED_COLUMNS: Final[frozenset[str]] = frozenset(
    {"Event", "FSC-A", "SSC-A", "FITC-A"}
)

# Raw column name -> harmonized field name.
FIELD_MAP: Final[dict[str, str]] = {
    "Event": "event_number",
    "FSC-A": "fsc_a",
    "SSC-A": "ssc_a",
    "FITC-A": "fitc_a",
}

# Fallback values for metadata fields absent from the source file.
DEFAULTS: Final[dict[str, str]] = {
    "operator": "unknown",
    "method": "unknown",
    "instrument": "flow_cytometer",
}
