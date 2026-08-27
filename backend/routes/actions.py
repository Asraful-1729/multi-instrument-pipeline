"""POST /api/actions/{migrate,generate-sample-data,run,reset} (BUILD_PLAN
task 7.3).

`reset` is a genuinely destructive action (truncates every data table) —
labeled as such here and requires explicit confirmation on the frontend
(BUILD_PLAN task 7.6) before it's ever called.
"""

from __future__ import annotations

from typing import Annotated, Any

import psycopg
from fastapi import APIRouter, Depends

from backend.deps import get_db
from backend.schemas import (
    DagRunOut,
    GenerateSampleDataResultOut,
    MigrateResultOut,
    ResetResultOut,
    TaskResultOut,
)
from pipeline.config import Settings
from pipeline.dag import run_pipeline
from pipeline.db import ALL_DATA_TABLES, apply_migrations
from scripts.generate_sample_data import generate

router = APIRouter(prefix="/api/actions", tags=["actions"])


@router.post("/migrate", response_model=MigrateResultOut)
def migrate(conn: Annotated[psycopg.Connection[Any], Depends(get_db)]) -> MigrateResultOut:
    applied = apply_migrations(conn)
    return MigrateResultOut(applied=applied)


@router.post("/generate-sample-data", response_model=GenerateSampleDataResultOut)
def generate_sample_data() -> GenerateSampleDataResultOut:
    settings = Settings()
    written = generate(settings.raw_data_dir)
    return GenerateSampleDataResultOut(written=[str(p) for p in written])


@router.post("/run", response_model=DagRunOut)
def run() -> DagRunOut:
    """Runs the full pipeline DAG once (freshness check -> ingest every
    connector's raw-data directory -> cross-instrument join). Synchronous:
    demo-scale data completes well within a normal HTTP request/response
    cycle, so no background-job/polling machinery is introduced for this."""
    result = run_pipeline()
    return DagRunOut(
        succeeded=result.succeeded,
        task_results=[
            TaskResultOut(
                task_id=r.task_id, succeeded=r.succeeded, attempts=r.attempts, error=r.error
            )
            for r in result.task_results
        ],
    )


@router.post("/reset", response_model=ResetResultOut)
def reset(conn: Annotated[psycopg.Connection[Any], Depends(get_db)]) -> ResetResultOut:
    """Destructive: truncates every data table (same tables/pattern as
    tests/conftest.py's `clean_db` fixture). A dev/demo convenience for
    starting over from a clean slate without tearing down the Postgres
    container — not a substitute for a real backup/restore story."""
    with conn.cursor() as cur:
        cur.execute(f"TRUNCATE {', '.join(ALL_DATA_TABLES)}")
    conn.commit()
    return ResetResultOut(tables_truncated=list(ALL_DATA_TABLES))
