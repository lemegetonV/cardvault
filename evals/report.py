"""Saves every real-model run to reports/, straight after the run.

The file is rewritten after each run, so a run that stops early (a laptop that goes to
sleep) still leaves every result so far. It is for people: read the replies, see which
checks failed and why, and label replies for calibrate.py. reports/ is ignored by git.
"""

import json
from datetime import datetime, timezone
from pathlib import Path

RUNS = []
FOLDER = Path(__file__).parent / "reports"
STAMP = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")  # one file per pytest session


def add(run):
    """Keep the run and write the file again, with every run so far."""
    RUNS.append(run)
    save()


def save():
    """Write the runs to reports/golden-<time>.json and return the file's path (or None)."""
    if not RUNS:
        return None
    FOLDER.mkdir(exist_ok=True)
    path = FOLDER / f"golden-{STAMP}.json"
    path.write_text(json.dumps(RUNS, indent=2))
    return path
