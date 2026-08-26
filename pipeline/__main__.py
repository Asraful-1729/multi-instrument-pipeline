"""Enables `python -m pipeline <command> ...` (BUILD_PLAN task 3.4)."""

from __future__ import annotations

import sys

from pipeline.cli import main

if __name__ == "__main__":
    sys.exit(main())
