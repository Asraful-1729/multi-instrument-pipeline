"""Shared FastAPI dependencies (BUILD_PLAN Stage 7)."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import psycopg

from pipeline.config import Settings
from pipeline.db import get_connection


def get_db() -> Iterator[psycopg.Connection[Any]]:
    """Per-request Postgres connection, closed after the request — mirrors
    the rest of this codebase's per-call-connection pattern
    (pipeline.db.get_connection); no new connection-pooling library
    introduced for the API."""
    conn = get_connection(Settings())
    try:
        yield conn
    finally:
        conn.close()
