"""Pipeline configuration, loaded from environment variables / .env.

Per AGENTS.md: config via .env + pydantic-settings, never hardcoded paths
or credentials.
"""

from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration for the load pipeline.

    Field names are matched case-insensitively against environment
    variables and .env entries (e.g. `database_url` <- `DATABASE_URL`),
    per pydantic-settings' default behavior.
    """

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    raw_data_dir: Path = Path("data/raw")
    processed_data_dir: Path = Path("data/processed")
    transform_version: str = "1"

    # Stage 5 (Orchestration & Reliability).
    alert_webhook_url: str | None = None
    """Slack-compatible incoming-webhook URL for pipeline.alerting. Unset
    by default: alerting degrades to a logged warning, not a crash, so a
    local/demo run without a configured webhook still works."""

    data_freshness_sla_hours: float = 24.0
    """See pipeline.freshness — how long a connector's raw-data directory
    may go without a new file before check_data_freshness() raises."""
