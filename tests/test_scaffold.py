"""Sanity checks for the repo skeleton (Stage 0)."""

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_directory_structure_matches_agents_md() -> None:
    expected_dirs = [
        "connectors/plate_reader",
        "connectors/hplc",
        "connectors/flow_cytometry",
        "connectors/qpcr",
        "schema",
        "pipeline",
        "analysis",
        "tests",
        "docs/adr",
        "data/raw",
    ]
    for rel in expected_dirs:
        assert (REPO_ROOT / rel).is_dir(), f"missing directory: {rel}"


def test_required_root_files_exist() -> None:
    for rel in ["docker-compose.yml", "pyproject.toml", ".env.example", "AGENTS.md"]:
        assert (REPO_ROOT / rel).is_file(), f"missing file: {rel}"
