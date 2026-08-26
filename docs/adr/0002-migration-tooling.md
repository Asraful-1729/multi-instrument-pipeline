# ADR 0002: Migration Tooling — Plain SQL, Not Alembic

**Status:** Accepted
**Date:** 2026-08-26
**Deciders:** Pipeline engineering

## Context

Stage 3 needs versioned, repeatable Postgres schema migrations for six
tables (`ingestion_runs`, `dead_letters`, and one `*_records` table per
connector). The two realistic options were Alembic (SQLAlchemy's migration
tool) or plain numbered `.sql` files applied by a small custom runner.

## Decision

Plain SQL migration files in `db/migrations/`, applied by
`pipeline.db.apply_migrations()`. Each file is one transaction; applied
filenames are recorded in a `schema_migrations` tracking table so a file is
never re-applied.

Reasons:
- This schema is six tables with no ORM layer anywhere else in the
  codebase (connectors write Polars DataFrames, not ORM models) — Alembic's
  main value (diffing SQLAlchemy models against live schema, autogenerating
  migrations) has nothing to attach to here. Adopting Alembic would mean
  adopting SQLAlchemy models purely to drive migrations, not because
  anything else in the pipeline needs an ORM.
- The schema-versioning discipline this project already committed to in
  ADR 0001 — immutable, additive-only, never edit a shipped version in
  place — is exactly what hand-written numbered SQL files enforce
  structurally: a file, once applied and committed, is never edited; a
  change is a new file.
- Down-migrations are deliberately not provided. Rolling back a schema
  change on data already loaded from immutable raw files is "re-run the
  loader after fixing forward," not "revert the schema under live data" —
  consistent with ADR 0001's migration policy for the record schema itself.

## Consequences

**Positive:**
- Zero new dependency; `psycopg` (already pinned) is sufficient to apply
  migrations.
- The migration files are the schema documentation — reading
  `db/migrations/*.sql` in order tells a reader the whole table history,
  with no ORM model indirection.

**Negative:**
- No autogeneration: every column change is hand-written SQL. Acceptable at
  six tables; would need revisiting if the schema grows substantially or
  needs conditional/branching migrations across environments.
- No built-in down-migration tooling. If a rollback is ever genuinely
  needed, it is a new forward migration that reverses the change, not a
  generated down-script.

## Revisit if

The schema grows past what a human comfortably hand-writes in SQL, or a
second consumer needs an ORM layer for its own reasons (at which point
Alembic would piggyback on real model definitions instead of existing only
to drive migrations).
