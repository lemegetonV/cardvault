"""Keeps every real-model run and saves them to reports/ when the run ends.

The file is for people: read the replies, see which checks failed and why, and label
replies for calibrate.py. reports/ is ignored by git.
"""

import json
from datetime import datetime, timezone
from pathlib import Path

RUNS = []
FOLDER = Path(__file__).parent / "reports"


def add(run):
    RUNS.append(run)


def save():
    """Write the runs to reports/golden-<time>.json and return the file's path (or None)."""
    if not RUNS:
        return None
    FOLDER.mkdir(exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    path = FOLDER / f"golden-{stamp}.json"
    path.write_text(json.dumps(RUNS, indent=2))
    return path
