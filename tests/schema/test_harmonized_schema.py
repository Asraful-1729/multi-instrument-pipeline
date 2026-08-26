"""Tests proving schema/harmonized_record_v1.json describes real connector
output, not aspiration (BUILD_PLAN.md task 2.2).

Each test parses a representative sample file with the real connector and
validates every resulting record against the harmonized schema. A schema
that only exists on disk and is never checked against a parser's actual
output can drift silently; these tests are what catches that drift.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest

from connectors.flow_cytometry.parser import parse_flow_cytometry_export
from connectors.hplc.parser import parse_hplc_report
from connectors.plate_reader.parser import parse_plate_reader_csv
from connectors.qpcr.parser import parse_qpcr_csv

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = REPO_ROOT / "schema" / "harmonized_record_v1.json"


@pytest.fixture(scope="module")
def validator() -> jsonschema.Draft202012Validator:
    """The harmonized_record_v1 schema, checked against the meta-schema."""
    schema = json.loads(SCHEMA_PATH.read_text())
    jsonschema.Draft202012Validator.check_schema(schema)
    return jsonschema.Draft202012Validator(schema)


def _assert_all_valid(
    validator: jsonschema.Draft202012Validator, records: list[dict[str, Any]]
) -> None:
    for record in records:
        errors = list(validator.iter_errors(record))
        assert not errors, f"record failed schema validation: {record}\n{errors}"


def test_plate_reader_record_matches_schema(
    tmp_path: Path, validator: jsonschema.Draft202012Validator
) -> None:
    csv_path = tmp_path / "plate.csv"
    csv_path.write_text(
        "well_id,absorbance,wavelength,timestamp,operator,method,instrument,run_date\n"
        "A1,0.512,450,2026-08-23T14:30:00,jsmith,endpoint,BioTek Synergy H1,2026-08-23\n"
    )
    result = parse_plate_reader_csv(csv_path)
    assert result.records.height == 1
    _assert_all_valid(validator, result.records.to_dicts())


def test_hplc_record_matches_schema(
    tmp_path: Path, validator: jsonschema.Draft202012Validator
) -> None:
    report_path = tmp_path / "hplc.txt"
    report_path.write_text(
        "Date: 2026-08-23\nOperator: jsmith\nMethod: gradient\nInstrument: Agilent 1260\n"
        "Peak RetTime Area Area% Height\n"
        "1 2.34 15000 45.2 3200\n"
    )
    result = parse_hplc_report(report_path)
    assert result.records.height == 1
    _assert_all_valid(validator, result.records.to_dicts())


def test_flow_cytometry_record_matches_schema(
    tmp_path: Path, validator: jsonschema.Draft202012Validator
) -> None:
    export_path = tmp_path / "flow.txt"
    export_path.write_text(
        "Date: 2026-08-23\nOperator: jsmith\nMethod: panel1\nInstrument: BD FACSCanto\n"
        "## Channels\nChannel: FITC-A\n  voltage: 400\n"
        "Event FSC-A SSC-A FITC-A\n"
        "1 50000 30000 1200\n"
    )
    result = parse_flow_cytometry_export(export_path)
    assert result.records.height == 1
    _assert_all_valid(validator, result.records.to_dicts())


def test_qpcr_record_matches_schema(
    tmp_path: Path, validator: jsonschema.Draft202012Validator
) -> None:
    csv_path = tmp_path / "qpcr.csv"
    csv_path.write_text(
        "sample_id,ct,target,well_position,operator,method,instrument,run_date\n"
        "S1,22.4,GAPDH,A1,jsmith,sybr,QuantStudio5,2026-08-23\n"
    )
    result = parse_qpcr_csv(csv_path)
    assert result.records.height == 1
    _assert_all_valid(validator, result.records.to_dicts())


def test_qpcr_null_ct_value_matches_schema(
    tmp_path: Path, validator: jsonschema.Draft202012Validator
) -> None:
    """No-amplification (empty Ct) must validate: null is a documented,
    distinct value for ct_value, not a schema violation."""
    csv_path = tmp_path / "qpcr.csv"
    csv_path.write_text(
        "sample_id,ct,target,well_position,operator,method,instrument,run_date\n"
        "S2,,GAPDH,A2,jsmith,sybr,QuantStudio5,2026-08-23\n"
    )
    result = parse_qpcr_csv(csv_path)
    assert result.records.height == 1
    records = result.records.to_dicts()
    assert records[0]["ct_value"] is None
    _assert_all_valid(validator, records)


def test_schema_rejects_record_missing_envelope_field(
    validator: jsonschema.Draft202012Validator,
) -> None:
    """A record missing a required envelope field (here: instrument) must
    fail — guards against the schema silently becoming too permissive."""
    record = {
        "run_date": "2026-08-23",
        "operator": "jsmith",
        "method": "endpoint",
        "source_file": "f.csv",
        "transform_version": "1",
        "ingested_at": "2026-08-23T00:00:00+00:00",
        "well_id": "A1",
        "absorbance": 0.1,
        "wavelength": 450.0,
        "timestamp": "2026-08-23T00:00:00",
    }
    assert not validator.is_valid(record)


def test_schema_rejects_record_matching_no_connector_payload(
    validator: jsonschema.Draft202012Validator,
) -> None:
    """A syntactically valid envelope with no connector-specific payload
    fields must fail the oneOf — it doesn't belong to any connector."""
    record = {
        "instrument": "mystery_instrument",
        "run_date": "2026-08-23",
        "operator": "jsmith",
        "method": "endpoint",
        "source_file": "f.csv",
        "transform_version": "1",
        "ingested_at": "2026-08-23T00:00:00+00:00",
    }
    assert not validator.is_valid(record)


def test_schema_rejects_wrong_typed_ct_value(
    validator: jsonschema.Draft202012Validator,
) -> None:
    """ct_value must be number-or-null, not an arbitrary string."""
    record = {
        "instrument": "QuantStudio5",
        "run_date": "2026-08-23",
        "operator": "jsmith",
        "method": "sybr",
        "source_file": "f.csv",
        "transform_version": "1",
        "ingested_at": "2026-08-23T00:00:00+00:00",
        "sample_id": "S1",
        "ct_value": "not-a-number",
        "target": "GAPDH",
        "well_position": "A1",
    }
    assert not validator.is_valid(record)
