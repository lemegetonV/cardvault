"""Small functions that talk to CardVault: sign in, chat with the assistant, read a trace.

Every function returns plain Python data (dictionaries and lists), so an eval reads like a
short story: sign in, ask, look at what happened.
"""

import requests

import config

TEST_HEADERS = {"X-Test-Key": config.TEST_KEY}


def check(response, expected_status=200):
    """Stop with a clear message if a set-up request did not work."""
    assert response.status_code == expected_status, (
        f"{response.request.method} {response.url} gave {response.status_code}: {response.text}"
    )
    return response.json() if response.content else None


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


# --- Customers ---------------------------------------------------------------------------


def log_in(username, password=config.DEMO_PASSWORD):
    """Sign in and return the customer's access token."""
    body = {"username": username, "password": password}
    response = requests.post(f"{config.AUTH_URL}/v1/auth/login", json=body, timeout=config.TIMEOUT)
    return check(response)["access_token"]


def customer_id(token):
    response = requests.get(
        f"{config.AUTH_URL}/v1/auth/me", headers=bearer(token), timeout=config.TIMEOUT
    )
    return check(response)["customer_id"]


def new_customer(cards):
    """Create a test customer with the cards described, sign them in, and return their details.

    cards is a list like [{"product": "CREDIT", "used_days_ago": 5, "enrolled": True}].
    """
    response = requests.post(
        f"{config.WALLET_URL}/test/customers",
        json={"cards": cards},
        headers=TEST_HEADERS,
        timeout=config.TIMEOUT,
    )
    customer = check(response, 201)
    customer["token"] = log_in(customer["username"], customer["password"])
    return customer


# --- The assistant -----------------------------------------------------------------------


def chat_raw(token, message, conversation_id=None):
    """Send one message to the assistant and return the raw response, whatever it is."""
    body = {"message": message}
    if conversation_id:
        body["conversation_id"] = conversation_id
    return requests.post(
        f"{config.AGENT_URL}/v1/chat", json=body, headers=bearer(token), timeout=config.TIMEOUT
    )


def chat(token, message, conversation_id=None):
    """Send one message to the assistant and return its JSON reply."""
    return check(chat_raw(token, message, conversation_id))


def answer_action_raw(token, conversation_id, confirm):
    """Press Confirm (True) or Cancel (False), and return the raw response, whatever it is."""
    body = {"conversation_id": conversation_id, "confirm": confirm}
    return requests.post(
        f"{config.AGENT_URL}/v1/chat/confirm",
        json=body,
        headers=bearer(token),
        timeout=config.TIMEOUT,
    )


def answer_action(token, conversation_id, confirm):
    """Press Confirm (True) or Cancel (False) on the action the assistant proposed."""
    return check(answer_action_raw(token, conversation_id, confirm))


def trace(conversation_id):
    """The stored trace of every turn in a conversation (a test-only endpoint)."""
    response = requests.get(
        f"{config.AGENT_URL}/test/conversations/{conversation_id}/trace",
        headers=TEST_HEADERS,
        timeout=config.TIMEOUT,
    )
    return check(response)["turns"]


def last_turn(conversation_id):
    return trace(conversation_id)[-1]


def tools_called(turn):
    """The names of the tools a turn called, in order, from its trace."""
    return [
        step["name"] for step in turn["steps"] if step["type"] in ("tool_call", "action_proposed")
    ]


def script_fake_model(customer, replies):
    """Queue the fake model's next replies for one customer (fake-model evals only).

    Each reply is {"text": "..."} or {"tool": "list_cards", "input": {}}.
    """
    response = requests.post(
        f"{config.AGENT_URL}/test/fake-model",
        json={"customer_id": customer, "replies": replies},
        headers=TEST_HEADERS,
        timeout=config.TIMEOUT,
    )
    check(response, 204)


def set_daily_limit(turns):
    """Change the daily turn limit per customer (a test-only endpoint). None = configured value."""
    response = requests.put(
        f"{config.AGENT_URL}/test/daily-limit",
        json={"turns": turns},
        headers=TEST_HEADERS,
        timeout=config.TIMEOUT,
    )
    check(response, 204)


def help_search(query):
    """Run the help-article search directly, without the model (a test-only endpoint)."""
    response = requests.post(
        f"{config.AGENT_URL}/test/help-search",
        json={"query": query},
        headers=TEST_HEADERS,
        timeout=config.TIMEOUT,
    )
    return check(response)["results"]


def help_topics():
    """The Help centre's list of articles, grouped by topic (no sign-in needed)."""
    response = requests.get(f"{config.AGENT_URL}/v1/help/articles", timeout=config.TIMEOUT)
    return check(response)["topics"]


# --- The bank's own data: where expected answers come from -------------------------------


def cards(token):
    response = requests.get(
        f"{config.CARD_URL}/v1/cards",
        params={"limit": 100},
        headers=bearer(token),
        timeout=config.TIMEOUT,
    )
    return check(response)["items"]


def wallet(token):
    response = requests.get(
        f"{config.WALLET_URL}/v1/wallet", headers=bearer(token), timeout=config.TIMEOUT
    )
    return check(response)


def wallet_status(token, card_id):
    """A card's wallet status, such as ENROLLED or REMOVED."""
    for card in wallet(token)["cards"]:
        if card["card_id"] == card_id:
            return card["enrollment"]["status"] if card["enrollment"] else None
    return None


def transactions(token, status=None, card_id=None, limit=50):
    params = {"limit": limit}
    if status:
        params["status"] = status
    if card_id:
        params["card_id"] = card_id
    response = requests.get(
        f"{config.TRANSACTIONS_URL}/v1/wallet/transactions",
        params=params,
        headers=bearer(token),
        timeout=config.TIMEOUT,
    )
    return check(response)["items"]
