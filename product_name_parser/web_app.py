"""Backward-compatible alias forwarding to `app.py`."""

from __future__ import annotations

import sys
from pathlib import Path

if __package__ is None or __package__ == "":
    _pkg_dir = Path(__file__).resolve().parent
    sys.path.insert(0, str(_pkg_dir.parent))
    __package__ = _pkg_dir.name

from .app import app, main  # noqa: F401

if __name__ == "__main__":
    main()
