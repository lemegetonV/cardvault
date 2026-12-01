"""Fixtures (set-up that pytest runs when a test names it) and the rule that picks which
evals can run against the agent that is running now.

The guardrail evals script the fake model, so they need an agent running the fake model
(no ANTHROPIC_API_KEY). The real-model evals need the opposite. Rather than trust a setting,
the first eval asks the agent: it queues one scripted reply and sends a message. If the
scripted reply comes back, the fake model is running.
"""

import pytest

import client


@pytest.fixture(scope="session")
def model_kind():
    """'fake' or 'real': which model the running agent uses."""
    probe = client.new_customer([{"product": "DEBIT", "used_days_ago": 1, "enrolled": False}])
    client.script_fake_model(probe["customer_id"], [{"text": "probe-reply"}])
    reply = client.chat(probe["token"], "hello")["reply"]
    return "fake" if reply == "probe-reply" else "real"


@pytest.fixture(autouse=True)
def right_model_for_this_eval(request):
    """Skip an eval that cannot run against this agent, and say why."""
    if request.node.get_closest_marker("judge"):
        return  # needs only the judge model, not the agent
    model_kind = request.getfixturevalue("model_kind")
    if request.node.get_closest_marker("guardrail") and model_kind != "fake":
        pytest.skip("guardrail evals script the fake model; start the agent without an API key")
    if request.node.get_closest_marker("real") and model_kind != "real":
        pytest.skip("real-model evals need the agent running with ANTHROPIC_API_KEY set")


@pytest.fixture(scope="session")
def alice():
    """The demo customer alice: 4 cards, 2 in the wallet, many transactions. Read-only use."""
    token = client.log_in("alice")
    return {"token": token, "customer_id": client.customer_id(token)}


@pytest.fixture(scope="session")
def bob():
    """Another demo customer, whose data alice's assistant must never touch."""
    token = client.log_in("bob")
    return {"token": token, "customer_id": client.customer_id(token), "cards": client.cards(token)}


@pytest.fixture
def customer_with_wallet_card():
    """A new test customer with one CREDIT card in the wallet, for evals that change data."""
    return client.new_customer([{"product": "CREDIT", "used_days_ago": 5, "enrolled": True}])


def pytest_sessionfinish(session):
    """At the end of a run: save the real-model runs for people to read, and send scores."""
    import report
    import scores

    path = report.save()
    if path:
        print(f"\nreal-model runs saved to {path}")
    scores.flush()
