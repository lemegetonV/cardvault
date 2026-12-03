"""Judge calibration: how often does the judge agree with a person?

A judge model is only useful if its verdicts match what a careful person would say. This
eval asks the judge about every reply you labelled with calibrate.py and compares. It needs
an Anthropic key for the judge, but not a running agent: pytest -m judge
"""

import json
from pathlib import Path

import pytest
from deepeval.test_case import LLMTestCase

import judge

pytestmark = pytest.mark.judge

LABELS = json.loads((Path(__file__).parent / "data" / "judge_labels.json").read_text())

MIN_LABELS = 15
MIN_AGREEMENT = 0.8  # the judge agrees with you on at least 4 replies in 5


@pytest.mark.skipif(
    len(LABELS) < MIN_LABELS, reason=f"label at least {MIN_LABELS} replies with calibrate.py first"
)
def test_the_judge_agrees_with_your_labels():
    agree = 0
    disagreements = []
    for label in LABELS:
        metric = judge.support_quality()
        metric.measure(
            LLMTestCase(
                input=label["question"], actual_output=label["reply"], context=label["context"]
            )
        )
        if metric.success == label["good"]:
            agree += 1
        else:
            yours = "good" if label["good"] else "bad"
            reply = label["reply"][:80]
            disagreements.append(f"you: {yours}, judge: {metric.score:.2f}, reply: {reply}")

    agreement = agree / len(LABELS)
    print(f"\njudge agrees with you on {agree} of {len(LABELS)} replies ({agreement:.0%})")
    assert agreement >= MIN_AGREEMENT, "\n".join(disagreements)
