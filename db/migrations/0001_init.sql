-- Migration 0001: initial audit-trail and harmonized-record tables.
--
-- One table per connector, not one wide table for all instruments, because
-- the four connectors' payload fields are structurally disjoint (see
-- docs/schema_decisions.md, "Discriminating connector type without a
-- dedicated field") — a single table would need ~13 nullable
-- instrument-specific columns where at most 4 are ever non-null for any
-- given row. Applied via pipeline/db.py; see docs/adr/0002-migration-tooling.md
-- for why this is a plain SQL file and not an Alembic migration.
--
-- Idempotency (BUILD_PLAN task 3.3): each *_records table has a UNIQUE
-- (source_file, row_hash) constraint. row_hash is a content hash of the
-- harmonized record excluding ingested_at (which changes on every parse of
-- the same source data) and run_id (which changes on every load
-- invocation) — see pipeline/load.py:_row_hash. Loading is an upsert on
-- this constraint, so re-running the loader on an unchanged source file
-- inserts zero new rows.

CREATE TABLE ingestion_runs (
    run_id UUID PRIMARY KEY,
    connector TEXT NOT NULL,
    source_file TEXT NOT NULL,
    started_at TIMESTAMPTZ NOT NULL,
    finished_at TIMESTAMPTZ,
    status TEXT NOT NULL CHECK (status IN ('running', 'success', 'failed')),
    records_loaded INTEGER NOT NULL DEFAULT 0,
    dead_letter_count INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX ingestion_runs_source_file_idx ON ingestion_runs (source_file);

-- Persisted counterpart of each connector's in-memory DeadLetter — queryable
-- SQL, not a Python object that vanishes when the process exits.
CREATE TABLE dead_letters (
    id BIGSERIAL PRIMARY KEY,
    run_id UUID NOT NULL REFERENCES ingestion_runs (run_id),
    connector TEXT NOT NULL,
    source_file TEXT NOT NULL,
    row_number INTEGER NOT NULL,
    raw_fragment TEXT NOT NULL,
    reason TEXT NOT NULL,
    detected_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX dead_letters_source_file_idx ON dead_letters (source_file);
CREATE INDEX dead_letters_run_id_idx ON dead_letters (run_id);

CREATE TABLE plate_reader_records (
    id BIGSERIAL PRIMARY KEY,
    run_id UUID NOT NULL REFERENCES ingestion_runs (run_id),
    row_hash TEXT NOT NULL,
    instrument TEXT NOT NULL,
    run_date TEXT NOT NULL,
    operator TEXT NOT NULL,
    method TEXT NOT NULL,
    well_id TEXT NOT NULL,
    absorbance DOUBLE PRECISION NOT NULL,
    wavelength DOUBLE PRECISION NOT NULL,
    "timestamp" TEXT NOT NULL,
    source_file TEXT NOT NULL,
    transform_version TEXT NOT NULL,
    ingested_at TIMESTAMPTZ NOT NULL,
    loaded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (source_file, row_hash)
);

CREATE TABLE hplc_records (
    id BIGSERIAL PRIMARY KEY,
    run_id UUID NOT NULL REFERENCES ingestion_runs (run_id),
    row_hash TEXT NOT NULL,
    instrument TEXT NOT NULL,
    run_date TEXT NOT NULL,
    operator TEXT NOT NULL,
    method TEXT NOT NULL,
    peak_number TEXT NOT NULL,
    retention_time DOUBLE PRECISION NOT NULL,
    area DOUBLE PRECISION NOT NULL,
    area_percent DOUBLE PRECISION NOT NULL,
    height DOUBLE PRECISION NOT NULL,
    source_file TEXT NOT NULL,
    transform_version TEXT NOT NULL,
    ingested_at TIMESTAMPTZ NOT NULL,
    loaded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (source_file, row_hash)
);

CREATE TABLE flow_cytometry_records (
    id BIGSERIAL PRIMARY KEY,
    run_id UUID NOT NULL REFERENCES ingestion_runs (run_id),
    row_hash TEXT NOT NULL,
    instrument TEXT NOT NULL,
    run_date TEXT NOT NULL,
    operator TEXT NOT NULL,
    method TEXT NOT NULL,
    event_number TEXT NOT NULL,
    fsc_a DOUBLE PRECISION NOT NULL,
    ssc_a DOUBLE PRECISION NOT NULL,
    fitc_a DOUBLE PRECISION NOT NULL,
    source_file TEXT NOT NULL,
    transform_version TEXT NOT NULL,
    ingested_at TIMESTAMPTZ NOT NULL,
    loaded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (source_file, row_hash)
);

CREATE TABLE qpcr_records (
    id BIGSERIAL PRIMARY KEY,
    run_id UUID NOT NULL REFERENCES ingestion_runs (run_id),
    row_hash TEXT NOT NULL,
    instrument TEXT NOT NULL,
    run_date TEXT NOT NULL,
    operator TEXT NOT NULL,
    method TEXT NOT NULL,
    sample_id TEXT NOT NULL,
    ct_value DOUBLE PRECISION,
    target TEXT NOT NULL,
    well_position TEXT NOT NULL,
    source_file TEXT NOT NULL,
    transform_version TEXT NOT NULL,
    ingested_at TIMESTAMPTZ NOT NULL,
    loaded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (source_file, row_hash)
);
