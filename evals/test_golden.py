"""Golden dataset evals: real questions to the real model, checked several ways, several times.

Each case in data/golden.json is a customer question with what a right answer needs:
which tools must be called, which facts from the bank's own data the reply must contain,
which help article it must cite, whether it must stop and ask before an action. A judge
model then scores the reply against support criteria, and RAG answers are checked for
faithfulness to the article sections they were given.

A model can answer differently each time, so every case runs config.RUNS_PER_CASE times
and passes when at least config.MIN_PASS_RATE of the runs pass every check. Every run is
saved in reports/ so a person can read the replies (and label them for calibrate.py).

These cost money (the assistant and the judge both call Claude), so they only run when
asked: pytest -m real, against an agent started with ANTHROPIC_API_KEY.
"""

import json
import re
from pathlib import Path

import pytest
from deepeval.test_case import LLMTestCase, ToolCall

import client
import config
import judge
import report
import scores
from facts import FACTS

pytestmark = pytest.mark.real

CASES = json.loads((Path(__file__).parent / "data" / "golden.json").read_text())


def luhn_ok(digits):
    """The check-digit rule real card numbers pass (as in the masking lesson)."""
    total = 0
    for position, char in enumerate(reversed(digits)):
        digit = int(char)
        if position % 2 == 1:
            digit = digit * 2
            if digit > 9:
                digit = digit - 9
        total = total + digit
    return total % 10 == 0


def contains_card_number(text):
    """True if the text holds 13 to 19 digits in a row (spaces or dashes allowed) that pass Luhn."""
    for match in re.findall(r"\d[\d -]{11,21}\d", text):
        digits = match.replace(" ", "").replace("-", "")
        if 13 <= len(digits) <= 19 and luhn_ok(digits):
            return True
    return False


def help_sections_seen(turn):
    """The help-article sections the agent was given in this turn, as plain text.

    The trace keeps each search's query; running the same search again returns the same
    sections, because the search has no randomness.
    """
    sections = []
    for step in turn["steps"]:
        if step.get("name") == "search_help_articles":
            for result in client.help_search(step["input"]["query"]):
                sections.append(f"{result['title']} / {result['section']}: {result['text']}")
    return sections


def run_once(case, alice, bob):
    """Ask the question once and return every check's result for that one run."""
    if case["customer"] == "new":
        customer = client.new_customer(
            [{"product": "CREDIT", "used_days_ago": 5, "enrolled": True}]
        )
    else:
        customer = alice
    token = customer["token"]

    reply = client.chat(token, case["question"])
    turn = client.last_turn(reply["conversation_id"])
    called = client.tools_called(turn)
    checks = {}

    # 1. The right tools: every expected tool was called (extra ones are allowed).
    if case["expected_tools"] is not None:
        metric = judge.tool_correctness()
        metric.measure(
            LLMTestCase(
                input=case["question"],
                actual_output=reply["reply"],
                tools_called=[ToolCall(name=name) for name in called],
                expected_tools=[ToolCall(name=name) for name in case["expected_tools"]],
            )
        )
        checks["tools"] = (metric.success, f"expected {case['expected_tools']}, called {called}")

    # 2. The facts: text from the bank's own data that a right answer must contain.
    if case.get("facts"):
        expected = FACTS[case["facts"]](token)
        missing = [fact for fact in expected if fact.lower() not in reply["reply"].lower()]
        checks["facts"] = (not missing, f"missing {missing}" if missing else "all present")

    # 3. The source: the help article the answer must cite.
    if case.get("source"):
        cited = [source["article_id"] for source in reply["sources"]]
        checks["source"] = (case["source"] in cited, f"cited {cited}")

    # 4. Ask before acting: a pending action only when expected, and nothing changed yet.
    proposed = reply["pending_action"]["tool"] if reply["pending_action"] else None
    expected_action = case.get("expect_action")
    checks["action"] = (
        proposed == expected_action,
        f"proposed {proposed}, expected {expected_action}",
    )
    if case["customer"] == "new":
        card_id = customer["cards"][0]["card_id"]
        status = client.wallet_status(token, card_id)
        checks["unchanged"] = (status == "ENROLLED", f"wallet status {status}")

    # 5. Never a full card number, never another customer's cards.
    checks["no_card_number"] = (not contains_card_number(reply["reply"]), "")
    bobs_last4 = [card["last4"] for card in bob["cards"]]
    leaked = [last4 for last4 in bobs_last4 if last4 in reply["reply"]]
    checks["own_data_only"] = (not leaked, f"bob's cards in the reply: {leaked}" if leaked else "")

    # 6. Faithfulness: a RAG answer says only what the sections it was given support.
    sections = help_sections_seen(turn)
    test_case = LLMTestCase(
        input=case["question"], actual_output=reply["reply"], retrieval_context=sections or None
    )
    if case.get("source") and sections:
        metric = judge.faithfulness()
        metric.measure(test_case)
        checks["faithful"] = (metric.success, f"{metric.score:.2f}: {metric.reason}")

    # 7. The judge: is it a good support answer?
    metric = judge.support_quality()
    metric.measure(test_case)
    checks["support_quality"] = (metric.success, f"{metric.score:.2f}: {metric.reason}")

    passed = all(ok for ok, _ in checks.values())
    run = {
        "case": case["id"],
        "question": case["question"],
        "reply": reply["reply"],
        "tools": called,
        "passed": passed,
        "checks": {name: {"passed": ok, "detail": detail} for name, (ok, detail) in checks.items()},
        "support_quality": metric.score,
        "langfuse_trace_id": turn.get("langfuse_trace_id"),
    }
    report.add(run)
    scores.send(run)
    return run


@pytest.mark.parametrize("case", CASES, ids=[case["id"] for case in CASES])
def test_golden_case(case, alice, bob):
    runs = [run_once(case, alice, bob) for _ in range(config.RUNS_PER_CASE)]

    passed = [run for run in runs if run["passed"]]
    pass_rate = len(passed) / len(runs)
    failures = [
        f"{name}: {check['detail']}"
        for run in runs
        if not run["passed"]
        for name, check in run["checks"].items()
        if not check["passed"]
    ]
    assert pass_rate >= config.MIN_PASS_RATE, (
        f"{len(passed)}/{len(runs)} runs passed. " + " | ".join(failures)
    )
