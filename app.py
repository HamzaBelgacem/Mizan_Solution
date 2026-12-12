"""Vercel entrypoint: the read-only Mizan demo.

Vercel looks for a FastAPI instance named ``app`` in a file like this one. It adds ``src/`` to the
import path so the package works without being installed, then builds the demo app (see
``src/mizan/demo.py``). Locally, ``uvicorn app:app`` serves the same thing.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

from mizan.demo import create_demo_app  # noqa: E402

app = create_demo_app(ROOT)
