"""CLI entrypoint: `python -m pipeline <command> ...` (BUILD_PLAN task 3.4).

Every log line uses structlog and includes source_file and connector (and,
once a run starts, run_id — bound inside pipeline.load itself), per
AGENTS.md's structured-logging rule.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import structlog

from pipeline.config import Settings
from pipeline.dag import run_pipeline
from pipeline.db import apply_migrations, get_connection
from pipeline.load import PARSERS, load_parse_result

logger = structlog.get_logger(__name__)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m pipeline",
        description="Multi-instrument ingestion pipeline CLI.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("migrate", help="Apply pending Postgres schema migrations.")

    load_parser = subparsers.add_parser(
        "load", help="Parse a source file with one connector and load it into Postgres + Parquet."
    )
    load_parser.add_argument(
        "connector", choices=sorted(PARSERS), help="Which connector to parse the file with."
    )
    load_parser.add_argument("path", type=Path, help="Path to the raw source file.")

    subparsers.add_parser(
        "run",
        help=(
            "Run the full pipeline DAG (freshness -> ingest every connector's "
            "raw-data directory -> cross-instrument join). See pipeline/dag.py."
        ),
    )

    return parser


def _cmd_migrate() -> int:
    conn = get_connection()
    try:
        applied = apply_migrations(conn)
    finally:
        conn.close()
    if applied:
        logger.info("migrations_applied", filenames=applied)
    else:
        logger.info("migrations_up_to_date")
    return 0


def _cmd_load(connector: str, path: Path) -> int:
    log = logger.bind(source_file=str(path), connector=connector)

    if not path.exists():
        log.error("source_file_not_found")
        return 1

    settings = Settings()
    conn = get_connection(settings)
    try:
        apply_migrations(conn)
        parse_fn = PARSERS[connector]
        result = parse_fn(path)
        summary = load_parse_result(conn, connector, result, settings=settings)
    except Exception:
        # CLI error boundary: log with full context and exit non-zero,
        # rather than letting a bare traceback reach the terminal as the
        # only signal. This is not a silent swallow — the process still
        # reports failure via its exit code, and pipeline.load itself
        # already recorded the failed run in ingestion_runs before this
        # exception reached here.
        log.exception("load_command_failed")
        return 1
    finally:
        conn.close()

    log.info(
        "load_command_succeeded",
        run_id=str(summary.run_id),
        records_loaded=summary.records_loaded,
        records_skipped_duplicate=summary.records_skipped_duplicate,
        dead_letter_count=summary.dead_letter_count,
    )
    return 0


def _cmd_run() -> int:
    result = run_pipeline()
    for task_result in result.task_results:
        log = logger.bind(task_id=task_result.task_id, attempts=task_result.attempts)
        if task_result.succeeded:
            log.info("task_succeeded")
        else:
            log.error("task_failed", error=task_result.error)
    return 0 if result.succeeded else 1


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "migrate":
        return _cmd_migrate()
    if args.command == "run":
        return _cmd_run()
    return _cmd_load(args.connector, args.path)


if __name__ == "__main__":
    sys.exit(main())
