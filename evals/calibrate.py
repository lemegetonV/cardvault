"""Label replies yourself, so the judge can be checked against a person.

    python calibrate.py reports/golden-20261201-120000.json

shows each reply from a real-model run, one at a time, and asks: is this a good support
answer? Type y or n (or s to skip). Your answers are added to data/judge_labels.json.
Then `pytest -m judge` asks the judge about the same replies and reports how often it agrees
with you. Label at least 15 replies, with some bad ones among them.
"""

import json
import sys
from pathlib import Path

LABELS = Path(__file__).parent / "data" / "judge_labels.json"


def main(report_file):
    runs = json.loads(Path(report_file).read_text())
    labels = json.loads(LABELS.read_text()) if LABELS.exists() else []
    already = {(label["question"], label["reply"]) for label in labels}

    for run in runs:
        if (run["question"], run["reply"]) in already:
            continue
        print("\n" + "=" * 70)
        print("Looked up:")
        for item in run.get("context", []):
            print("  ", item[:300])  # the first 300 characters of each lookup
        print("Customer:", run["question"])
        print("Assistant:", run["reply"])
        answer = input("Good support answer? [y/n/s] ").strip().lower()
        if answer in ("y", "n"):
            labels.append(
                {
                    "question": run["question"],
                    "reply": run["reply"],
                    "context": run.get("context", []),
                    "good": answer == "y",
                }
            )
            already.add((run["question"], run["reply"]))
            LABELS.write_text(json.dumps(labels, indent=2))

    print(f"\n{len(labels)} labels in {LABELS}")


if __name__ == "__main__":
    main(sys.argv[1])
