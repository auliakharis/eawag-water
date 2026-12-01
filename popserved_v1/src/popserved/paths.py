"""Filesystem layout. Override the data root with the POPSERVED_DATA environment variable."""

from __future__ import annotations

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = Path(os.environ.get("POPSERVED_DATA", REPO_ROOT / "data"))
RAW = DATA_DIR / "raw"
INTERIM = DATA_DIR / "interim"
PROCESSED = DATA_DIR / "processed"
REFERENCE = Path(__file__).resolve().parent / "reference"


def ensure_dirs() -> None:
    for d in (RAW, INTERIM, PROCESSED):
        d.mkdir(parents=True, exist_ok=True)
