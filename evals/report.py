"""Saves every real-model run to reports/, straight after the run.

The file is rewritten after each run, so a run that stops early (a laptop that goes to
sleep) still leaves every result so far. It is for people: read the replies, see which
checks failed and why, and label replies for calibrate.py. reports/ is ignored by git.

With pytest -n 4, four worker processes run evals at the same time and each writes its own
part (golden-<time>-gw0.json, -gw1 ...). When the whole run ends, join_parts() puts them
together into one golden-<time>.json.
"""

import json
import os
from pathlib import Path

RUNS = []
FOLDER = Path(__file__).parent / "reports"


def file_for_this_process():
    stamp = os.environ["EVAL_REPORT_STAMP"]  # set once in conftest.py, shared by the workers
    worker = os.getenv("PYTEST_XDIST_WORKER")  # "gw0", "gw1" ... only when run with -n
    name = f"golden-{stamp}-{worker}.json" if worker else f"golden-{stamp}.json"
    return FOLDER / name


def add(run):
    """Keep the run and write this process's file again, with every run so far."""
    RUNS.append(run)
    FOLDER.mkdir(exist_ok=True)
    file_for_this_process().write_text(json.dumps(RUNS, indent=2))


def join_parts():
    """After a parallel run: join the workers' parts into one file and return its path."""
    stamp = os.environ["EVAL_REPORT_STAMP"]
    parts = sorted(FOLDER.glob(f"golden-{stamp}-gw*.json"))
    if not parts:
        return None
    runs = []
    for part in parts:
        runs.extend(json.loads(part.read_text()))
    runs.sort(key=lambda run: run["case"])  # each case's runs together, as in a normal run
    joined = FOLDER / f"golden-{stamp}.json"
    joined.write_text(json.dumps(runs, indent=2))
    for part in parts:
        part.unlink()
    return joined
