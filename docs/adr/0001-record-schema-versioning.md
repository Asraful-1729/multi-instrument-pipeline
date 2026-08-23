# ADR 0001: Record Schema Versioning

**Status:** Accepted
**Date:** 2026-08-23
**Deciders:** Pipeline engineering

## Context

The harmonized record schema (`schema/harmonized_record_v{N}.json`) is the
contract between four instrument connectors (plate_reader, hplc,
flow_cytometry, qpcr) and the downstream load/analysis layers. Once records
are ingested into Postgres and Parquet, they must remain queryable and
reproducible indefinitely.

Two failure modes are unacceptable:

1. **Silent schema drift** — a field rename or type change in v1 breaks
   every downstream query and analysis notebook without any signal.
2. **Irreversible data loss** — dropping or re-typing a field in-place means
   historical records can no longer be validated against the schema that
   produced them.

## Decision

Schema versions are **immutable** and **additive-only**.

- A change to any existing field (rename, re-type, remove, semantic change)
  requires a **new version file** (`harmonized_record_v{N+1}.json`). The old
  version file is never edited or deleted.
- A new version may only **add** new optional fields. It may not remove,
  rename, or change the type of any field present in the prior version.
- Every harmonized record carries a `transform_version` field that identifies
  which schema version produced it. This enables:
  - Lineage: any record can be traced back to the exact schema that shaped it.
  - Migration: downstream consumers can branch on `transform_version` to
    handle fields that differ between versions.
  - Rollback: if a new version is found to be defective, old records remain
    valid against their original schema.
- The `schema/` directory accumulates version files over time. All versions
  are retained for lineage and audit.

## Consequences

**Positive:**
- Historical data remains valid and queryable against its original schema.
- Downstream consumers can adopt new fields incrementally.
- Audit and reproducibility are preserved: every record is self-describing
  about which schema version produced it.

**Negative:**
- The `schema/` directory grows over time (mitigated: version files are small
  JSON documents).
- Downstream consumers must handle multiple schema versions (mitigated:
  additive-only means old consumers simply ignore new fields).
- A breaking change (e.g., correcting a wrong type) requires a new version
  and a migration path, not a quick fix.

## Migration policy

When a breaking change is unavoidable (e.g., a field was typed incorrectly in
v1):

1. Publish `harmonized_record_v{N+1}.json` with the corrected field.
2. Write a one-time migration script that re-harmonizes affected records from
   raw source files into the new version.
3. Both versions coexist in the store; `transform_version` distinguishes them.
4. Document the migration in `docs/schema_decisions.md`.
