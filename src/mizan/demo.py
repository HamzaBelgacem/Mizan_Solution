"""The read-only public demo.

A serverless host such as Vercel has no writable project directory, no background workers and
short-lived processes, so the normal ``mizan serve`` (SQLite file, runs started from the UI)
cannot work there. The demo instead loads runs that were recorded ahead of time and shipped in
the repository (``demo/runs/*.json``) into a scratch database in the system temp directory and
serves the same dashboard with every action that changes anything disabled.

Refresh the recorded runs with ``mizan export`` (see ``demo/README.md``).
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from fastapi import FastAPI

from .server import create_app

DEMO_CONFIG = Path("examples") / "event_concierge" / "mizan.yaml"
DEMO_RUNS = Path("demo") / "runs"


def create_demo_app(root: str | Path | None = None) -> FastAPI:
    """Build the read-only demo app. ``root`` is the repository root (default: two levels up)."""
    base = Path(root) if root else Path(__file__).resolve().parents[2]
    config = base / DEMO_CONFIG
    runs = base / DEMO_RUNS
    if not config.exists() or not runs.exists():
        raise FileNotFoundError(
            f"Demo files not found under {base}: expected {DEMO_CONFIG} and {DEMO_RUNS}. "
            "Run the demo from a full checkout of the repository."
        )
    scratch = Path(tempfile.gettempdir()) / "mizan-demo" / "runs.db"
    return create_app(config, read_only=True, store_path=scratch, seed_dir=runs)
