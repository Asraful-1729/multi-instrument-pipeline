"""Tests for backend.main (app wiring, health check)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from backend.main import app

client = TestClient(app)


def test_health_check_returns_ok() -> None:
    """No Postgres needed — the health check doesn't touch the DB."""
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
