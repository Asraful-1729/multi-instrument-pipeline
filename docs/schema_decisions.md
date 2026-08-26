# Schema Decisions

Companion to `schema/harmonized_record_v1.json` and
`docs/adr/0001-record-schema-versioning.md`. That ADR covers *how* schema
versions evolve; this document covers *why v1 looks the way it does* — every
field's provenance, and every non-obvious modeling choice made while
building it (BUILD_PLAN.md task 2.4).

## Field provenance

| Field | Connector(s) | Type | Default / nullability | Rationale |
|---|---|---|---|---|
| `instrument` | all | string | defaults to a per-connector string (`plate_reader`, `hplc`, `flow_cytometer`, `qpcr`) when the source file doesn't specify one | Free-text provenance of the physical instrument. **Not** a reliable discriminator of which connector parsed the record — see [Discriminating connector type](#discriminating-connector-type-without-a-dedicated-field) below. |
| `run_date` | all | string, no format constraint | derived from a timestamp column or file mtime when absent | Some connectors pass through a raw `run_date` source column verbatim, unvalidated. A stricter `format: date` would reject a real record whose source data uses e.g. `MM/DD/YYYY`. Laxness here is deliberate, not an oversight — see [`run_date` is intentionally unvalidated](#run_date-is-intentionally-unvalidated). |
| `operator` | all | string | `"unknown"`, never null | Downstream queries (grouping, filtering) assume a non-null operator. A missing operator is a data-quality fact worth keeping (`"unknown"` is greppable), not a value worth losing to `null`. |
| `method` | all | string | `"unknown"`, never null | Same rationale as `operator`. |
| `source_file` | all | string | always the exact path parsed | Lineage anchor per ADR 0001 — every harmonized row must trace back to one raw file. |
| `transform_version` | all | string | `TRANSFORM_VERSION` env var, defaults to `"1"` | Identifies which schema version produced the record, per ADR 0001. |
| `ingested_at` | all | string, RFC3339 `date-time` | set by the connector at parse time | Always machine-generated (`datetime.now(UTC).isoformat()`), so — unlike `run_date` and `timestamp` — it's safe to constrain to the strict `date-time` format. |
| `well_id` | plate_reader | string | required, non-empty | Plate well label (e.g. `"A1"`). Duplicates are permitted (both rows kept) and flagged in the dead-letter list for review, not rejected outright — a real plate can legitimately be re-read. |
| `absorbance`, `wavelength` | plate_reader | number | required | Raw measurement values; no unit conversion performed. |
| `timestamp` | plate_reader | string | required, ISO 8601 | Validated by the parser (`datetime.fromisoformat`) before a record is ever emitted, but not schema-constrained to RFC3339 `date-time` — see [`run_date` is intentionally unvalidated](#run_date-is-intentionally-unvalidated) (the same reasoning applies: a bare local ISO 8601 timestamp like `2026-08-23T14:30:00` is valid input and valid `fromisoformat` output, but fails RFC3339's stricter offset requirement). |
| `peak_number` | hplc | string | required | Kept as the raw token, not cast to int — some vendor reports use non-numeric peak labels. |
| `retention_time`, `area`, `height` | hplc | number | required | Raw measurement values. |
| `area_percent` | hplc | number, `0`–`100` | required | The one payload field with a bounded range in v1 — it's a percentage by definition, so the bound is a real invariant, not an arbitrary tightening. |
| `event_number` | flow_cytometry | string | required | Same rationale as `peak_number`. |
| `fsc_a`, `ssc_a`, `fitc_a` | flow_cytometry | number | required | Raw fluorescence intensities. |
| `sample_id` | qpcr | string | required, non-empty | The only connector that extracts a sample-level identifier — see [`plate_reader` has no `sample_id`](#plate_reader-has-no-sample_id-stage-4-depends-on-this) below. |
| `ct_value` | qpcr | number or `null` | `null` = no amplification detected | A deliberate, documented value, not a missing-data placeholder. Schema uses `type: ["number", "null"]` explicitly so "no amplification" is checkable, not just true in prose. |
| `target` | qpcr | string | required, non-empty | Gene/probe name. |
| `well_position` | qpcr | string | may be `""` | Empty when the source has no `well_position` column, or when present-but-empty (the latter is additionally flagged as a plate-layout-mismatch dead-letter, though the record itself is still emitted — never dropped silently). |

## Discriminating connector type without a dedicated field

`schema/harmonized_record_v1.json` needs to validate "this record came from
exactly one of the four connectors," but it does **not** use `instrument` as
a discriminator (e.g. `oneOf` + `const` on `instrument`). `instrument` is
free text supplied by the source file when present (see the plate_reader
docstring: `instrument = _cell_str(row.get("instrument")) or
DEFAULTS["instrument"]`) — a plate-reader CSV could legitimately set
`instrument` to `"BioTek Synergy H1"`, which is not equal to the literal
`"plate_reader"` any discriminator branch would have to match on. Using it
as a discriminator would mean the schema only validates records that *don't*
specify their own instrument name — backwards.

Instead, the four connectors' payload field sets are **structurally
disjoint** (no field name is shared across more than one connector's
required fields — `well_id`/`absorbance`/`wavelength`/`timestamp` vs.
`peak_number`/`retention_time`/`area`/`area_percent`/`height` vs.
`event_number`/`fsc_a`/`ssc_a`/`fitc_a` vs.
`sample_id`/`ct_value`/`target`/`well_position`). The schema's `oneOf`
branches each declare their connector's fields as `required`, so a record
matches exactly one branch based on which fields it actually has — no
dedicated discriminator field needed, and no risk of the schema being
fooled by a source file's free-text `instrument` value.
`tests/schema/test_harmonized_schema.py` includes negative tests proving a
record with no connector's full field set, and a record matching more than
zero-or-multiple branches, both fail validation as expected.

If a future connector's fields overlap with an existing one's, this
approach breaks and the schema will need an explicit `record_type` (or
similar) field set by the parser itself, not sourced from raw data. That is
a v2 change (ADR 0001: additive-only) — not a concern for v1's four
connectors today.

## `run_date` is intentionally unvalidated

`envelope.run_date` and `plate_reader_payload.timestamp` are typed as plain
non-empty strings, not `format: date` / `format: date-time`. Two of the four
connectors (`plate_reader`, `qpcr`) accept a `run_date` column straight from
the source CSV, unparsed and unvalidated — constraining the schema to a
strict date format would make the schema *stricter than the connectors
already are*, and would reject records the connectors themselves already
accept as valid. Tightening `run_date` validation is a legitimate future
improvement, but it means teaching every connector that reads a `run_date`
column to validate it at parse time first (dead-lettering malformed dates
the way malformed timestamps already are) — a connector change, not just a
schema change. Track it as its own task if it's wanted; don't silently
narrow the schema ahead of the parsers.

## `flow_cytometry` parses text exports, not binary FCS

The `flow_cytometry` connector (`connectors/flow_cytometry/parser.py`)
parses a plain-text export format: a `## Channels` metadata block plus a
whitespace-delimited event table. It does not read binary FCS 2.0/3.0 files.
The two `.fcs` binary sample files checked into
`data/raw/flow_cytometry/` (`data1.fcs`, `3FITC_4PE_004.fcs`) are reference
material downloaded during `1.3` and are not read by any code path or
exercised by any test — a reviewer diffing the connector against those files
would reasonably conclude the connector is incomplete or broken.

Decision: keep the connector as a **text-export** parser (many flow
cytometers' analysis software can export a plain-text summary alongside the
proprietary binary FCS file, which is the realistic input this connector
targets) and make that explicit rather than implicit:
- The connector and its docstring already say "FCS-style" text export —
  accurate, but easy to misread as "parses FCS files." No rename needed in
  code; this doc is the place that spells out the distinction for a reader
  who only skims file names.
- The two binary `.fcs` files are removed from `data/raw/flow_cytometry/` in
  Stage 6 (`6.1`) when the synthetic sample-data generator replaces them —
  keeping unused binary fixtures around past that point would be exactly the
  kind of unexplained artifact this document exists to prevent.
- True binary FCS support (via a library such as `flowio` or `fcsparser`) is
  out of scope for v1. If it's wanted later, it is a new connector
  (`connectors/flow_cytometry_fcs/` or similar) or a v2 schema change, not a
  silent rewrite of the existing text-export connector.

## `plate_reader` has no `sample_id` — Stage 4's join key (decided)

`connectors/plate_reader` extracts `well_id`; it does not extract or derive
a `sample_id`. Only `connectors/qpcr` has both `sample_id` and
`well_position`. This matters directly for Stage 4's cross-instrument join:
the original plan text ("join plate_reader and qpcr results by sample ID")
does not match what either connector actually emits.

**Decision (task `4.1`):** join on `plate_reader.well_id ==
qpcr.well_position`, scoped to matching `run_date` — a plate reader and a
qPCR instrument run against the same physical plate share well positions
and a run date, not a shared `sample_id` concept.

An earlier draft of this note also said "scoped to the same
`run_date`/instrument run" — that's imprecise and has been corrected here:
`instrument` cannot be part of the join condition, because the two
connectors' `instrument` fields identify two different physical devices
(e.g. `"BioTek Synergy H1"` vs. `"QuantStudio5"`) and can never be equal to
each other. The only genuinely shared scoping field the harmonized schema
provides is `run_date`.

**Known limitation, not hidden:** `run_date` alone cannot distinguish two
different plates run on the same day — the harmonized schema has no
batch/experiment/plate identifier linking a specific plate-reader run to a
specific qPCR run. `analysis/cross_instrument_join.py`'s module docstring
flags this explicitly. Adding a shared run/batch identifier is a legitimate
future schema v2 addition if this pipeline needs to support multiple plates
per day; out of scope for `v1` and for Stage 4.

Plate-reader's own duplicate-`well_id` behavior (both rows kept, flagged in
dead-letters, never dropped — see `1.1`) means a single well can
legitimately produce more than one `plate_reader_records` row for the same
`run_date`. The join reflects this honestly: it can fan out (one qpcr row
matching two plate-reader rows for the same well/date), rather than
picking one arbitrarily and silently discarding the other.
