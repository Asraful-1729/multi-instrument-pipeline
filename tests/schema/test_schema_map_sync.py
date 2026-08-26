"""Proves each connector's schema_map.py and schema/harmonized_record_v1.json
describe the same set of fields (BUILD_PLAN.md task 2.3).

The harmonized field set a connector actually emits is reconstructible from
its schema_map module alone: every field is either a raw-column mapping
(FIELD_MAP.values()), a fallback-only field (DEFAULTS.keys(), for fields a
connector derives rather than maps 1:1 from a column), or one of the four
fields every connector derives itself (source_file, transform_version,
ingested_at, run_date). If a connector's parser.py starts emitting a field
schema_map.py doesn't account for, or the schema isn't updated to match,
this test fails — instead of the drift surviving until a downstream
consumer chokes on an unexpected or missing field.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import ModuleType

import pytest

from connectors.flow_cytometry import schema_map as flow_cytometry_schema_map
from connectors.hplc import schema_map as hplc_schema_map
from connectors.plate_reader import schema_map as plate_reader_schema_map
from connectors.qpcr import schema_map as qpcr_schema_map

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = REPO_ROOT / "schema" / "harmonized_record_v1.json"

# Fields every connector derives itself rather than reading from a raw
# column mapped in FIELD_MAP or defaulted in DEFAULTS.
_DERIVED_FIELDS = frozenset({"source_file", "transform_version", "ingested_at", "run_date"})

# (schema_map module, $defs key of that connector's payload schema)
_CONNECTORS: list[tuple[ModuleType, str]] = [
    (plate_reader_schema_map, "plate_reader_payload"),
    (hplc_schema_map, "hplc_payload"),
    (flow_cytometry_schema_map, "flow_cytometry_payload"),
    (qpcr_schema_map, "qpcr_payload"),
]


def _harmonized_fields_from_schema_map(module: ModuleType) -> frozenset[str]:
    """Reconstruct the set of harmonized field names a connector emits,
    from its schema_map module's FIELD_MAP and DEFAULTS alone."""
    field_map: dict[str, str] = module.FIELD_MAP
    defaults: dict[str, str] = module.DEFAULTS
    return frozenset(field_map.values()) | frozenset(defaults.keys()) | _DERIVED_FIELDS


def _schema_fields(schema: dict[str, object], payload_key: str) -> frozenset[str]:
    """The full field set the schema declares for one connector: the shared
    envelope plus that connector's payload branch."""
    defs = schema["$defs"]
    assert isinstance(defs, dict)
    envelope = defs["envelope"]["properties"]  # type: ignore[index]
    payload = defs[payload_key]["properties"]  # type: ignore[index]
    return frozenset(envelope.keys()) | frozenset(payload.keys())


@pytest.mark.parametrize(
    "module,payload_key",
    _CONNECTORS,
    ids=[m.__name__ for m, _ in _CONNECTORS],
)
def test_schema_map_matches_harmonized_schema(module: ModuleType, payload_key: str) -> None:
    schema = json.loads(SCHEMA_PATH.read_text())
    expected = _harmonized_fields_from_schema_map(module)
    actual = _schema_fields(schema, payload_key)
    assert expected == actual, (
        f"{module.__name__} and {payload_key} in harmonized_record_v1.json disagree: "
        f"only in schema_map: {expected - actual}; only in schema: {actual - expected}"
    )
