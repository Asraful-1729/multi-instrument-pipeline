"""Failure alerting via a generic HTTP webhook (BUILD_PLAN task 5.3).

Uses stdlib `urllib.request`, not a new HTTP-client dependency: posting one
JSON payload to a webhook doesn't need `requests`/`httpx`'s feature set,
and this project already avoids adding a dependency that doesn't pull its
weight (see ADR 0002's reasoning for the same call on Alembic).

Payload shape is Slack-incoming-webhook compatible (a `{"text": ...}`
JSON body), which is also accepted by most generic webhook receivers
(e.g. a test endpoint, or Microsoft Teams via a connector) without change.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass

import structlog

logger = structlog.get_logger(__name__)

_TIMEOUT_SECONDS = 10.0


@dataclass(frozen=True, slots=True)
class FailureAlert:
    """What to tell an on-call person about one failed ingestion attempt.

    Deliberately does not carry the Stage 3 `run_id`: that identifier is
    generated inside `pipeline.load.load_parse_result` and only exists in
    its local scope by the time a failure occurs, so it isn't available at
    the call sites that raise this alert (pipeline.dag's task wrapper,
    which doesn't reach inside load_parse_result's internals). Trading
    exact run_id propagation for that decoupling is deliberate — see
    docs/adr/0003-airflow-dependency-scope.md. `reason` includes a ready-
    to-run SQL query against `ingestion_runs` that finds the exact failed
    run for (connector, source_file), which is what "doesn't have to go
    spelunking in logs" actually requires — a query, not necessarily a
    bare UUID inline in a chat message.
    """

    connector: str
    source_file: str
    reason: str


def _sql_literal(value: str) -> str:
    """Quote *value* as a SQL string literal for display in an alert
    message. This text is never executed by our own code — it's advisory,
    for a human to copy into a SQL client — but it should still be
    syntactically correct if source_file/connector ever contains a quote."""
    return "'" + value.replace("'", "''") + "'"


def _lookup_query(connector: str, source_file: str) -> str:
    return (
        "SELECT run_id, status, finished_at FROM ingestion_runs "
        f"WHERE connector = {_sql_literal(connector)} "
        f"AND source_file = {_sql_literal(source_file)} "
        "ORDER BY started_at DESC LIMIT 1;"
    )


def send_failure_alert(webhook_url: str | None, alert: FailureAlert) -> bool:
    """POST *alert* to *webhook_url*. Returns True if the webhook accepted
    it, False otherwise (including when webhook_url is unset).

    Never raises. A failed *alert delivery* must not mask or escalate the
    original failure it exists to report — this matters especially as an
    Airflow `on_failure_callback`, where a callback that itself raises
    produces a second, confusing failure on top of the real one. A failed
    delivery is logged (so it's visible in structured logs even though the
    alert itself didn't reach anyone), not silently dropped.
    """
    log = logger.bind(connector=alert.connector, source_file=alert.source_file)

    if not webhook_url:
        log.warning("alert_not_sent_no_webhook_configured", reason=alert.reason)
        return False

    text = (
        f":rotating_light: Ingestion failed — connector={alert.connector} "
        f"source_file={alert.source_file}\nreason: {alert.reason}\n"
        f"lookup: {_lookup_query(alert.connector, alert.source_file)}"
    )
    body = json.dumps({"text": text}).encode("utf-8")
    request = urllib.request.Request(
        webhook_url, data=body, headers={"Content-Type": "application/json"}, method="POST"
    )

    try:
        # urlopen() raises HTTPError for any non-2xx response (it doesn't
        # return a response object to inspect a bad status from) — caught
        # specifically below, before the broader URLError case, since
        # HTTPError is itself a URLError subclass.
        with urllib.request.urlopen(request, timeout=_TIMEOUT_SECONDS):
            pass
    except urllib.error.HTTPError as exc:
        log.error("alert_delivery_rejected", status=exc.code, reason=alert.reason)
        return False
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        log.error("alert_delivery_failed", error=str(exc), reason=alert.reason)
        return False

    log.info("alert_sent", reason=alert.reason)
    return True
