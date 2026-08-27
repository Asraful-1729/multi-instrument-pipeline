"""Tests for pipeline.alerting (BUILD_PLAN task 5.3)."""

from __future__ import annotations

import http.server
import json
import threading
from collections.abc import Iterator

import pytest

from pipeline.alerting import FailureAlert, send_failure_alert


@pytest.fixture
def webhook_server() -> Iterator[tuple[str, list[dict[str, object]]]]:
    """A real local HTTP server standing in for a Slack webhook — exercises
    the actual urllib.request POST path, not a mocked one."""
    received: list[dict[str, object]] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers["Content-Length"])
            body = self.rfile.read(length)
            received.append(json.loads(body))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *_args: object) -> None:
            pass  # silence default stderr request logging

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", received
    finally:
        server.shutdown()
        thread.join(timeout=5)


def test_send_failure_alert_posts_to_webhook(
    webhook_server: tuple[str, list[dict[str, object]]],
) -> None:
    url, received = webhook_server
    alert = FailureAlert(connector="qpcr", source_file="qpcr.csv", reason="ValueError: boom")

    result = send_failure_alert(url, alert)

    assert result is True
    assert len(received) == 1
    text = received[0]["text"]
    assert isinstance(text, str)
    assert "qpcr" in text
    assert "qpcr.csv" in text
    assert "boom" in text
    assert "ingestion_runs" in text  # the lookup-query hint


def test_send_failure_alert_returns_false_when_webhook_unset() -> None:
    alert = FailureAlert(connector="qpcr", source_file="qpcr.csv", reason="boom")
    assert send_failure_alert(None, alert) is False


def test_send_failure_alert_returns_false_on_unreachable_webhook() -> None:
    """Must not raise even when the webhook can't be reached at all —
    this is exactly the case where a raising alert-sender would create a
    second, confusing failure on top of the real one."""
    alert = FailureAlert(connector="qpcr", source_file="qpcr.csv", reason="boom")
    # Port 1 is a reserved, always-refused port — a fast, reliable
    # "unreachable" without depending on external network behavior.
    result = send_failure_alert("http://127.0.0.1:1/webhook", alert)
    assert result is False


@pytest.fixture
def rejecting_webhook_server() -> Iterator[str]:
    """A webhook that's reachable but rejects every request — distinct
    from the unreachable-connection case above."""

    class RejectingHandler(http.server.BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers["Content-Length"])
            self.rfile.read(length)
            self.send_response(500)
            self.end_headers()

        def log_message(self, *_args: object) -> None:
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), RejectingHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        thread.join(timeout=5)


def test_send_failure_alert_returns_false_on_non_2xx_response(
    rejecting_webhook_server: str,
) -> None:
    alert = FailureAlert(connector="qpcr", source_file="qpcr.csv", reason="boom")
    result = send_failure_alert(rejecting_webhook_server, alert)
    assert result is False


def test_sql_lookup_hint_escapes_single_quotes() -> None:
    """A source_file path containing a quote must not produce a broken
    (or, worse, injectable-looking) SQL snippet in the alert text."""
    from pipeline.alerting import _lookup_query

    query = _lookup_query("qpcr", "data/raw/qpcr/o'brien_run.csv")
    assert "o''brien_run.csv" in query
