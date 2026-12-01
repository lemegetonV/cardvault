"""The assistant's tools: what the model may ask agent-service to do.

Each tool has two halves:

* a **definition** (name, description, JSON Schema of its input) that is sent to the model,
  so it knows the tool exists and how to call it;
* a **function** that agent-service runs when the model asks for the tool. It calls one of
  the bank's customer APIs with the customer's own access token.

The model never supplies a customer id. Every bank API reads the customer from the token,
so the assistant can only ever see the signed-in customer's own data.

There are two kinds of tool:

* **read-only tools** (``TOOL_FUNCTIONS``) run as soon as the model asks. One of them,
  ``search_help_articles``, reads the bank's help articles instead of a bank API (RAG, see
  ``help_articles.py``);
* **action tools** (``ACTION_FUNCTIONS``) change something at the bank. The graph never runs
  one straight away: it pauses and asks the customer to confirm first (see ``graph.py``).
"""

from __future__ import annotations

import os
from typing import Any

from services.agent import help_articles
from shared import http_client

CARD_URL = os.environ.get("CARD_URL", "http://card:8002")
ENROLLMENT_URL = os.environ.get("ENROLLMENT_URL", "http://enrollment:8003")
WALLET_TXN_URL = os.environ.get("WALLET_TXN_URL", "http://wallet-txn:8004")

TRANSACTION_STATUSES = [
    "AUTHORIZED",
    "SETTLED",
    "DECLINED",
    "REVERSED",
    "PARTIALLY_REVERSED",
    "REFUNDED",
    "PARTIALLY_REFUNDED",
]

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "get_wallet_status",
        "description": (
            "Get the customer's checkout wallet: every card with its wallet eligibility (and "
            "the first reason it is not eligible), its enrolment status (for example ENROLLED, "
            "PENDING, REMOVED) and whether the customer opted out of the wallet."
        ),
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "list_cards",
        "description": (
            "List the customer's cards: card_id, product (CREDIT, DEBIT or PREPAID), last 4 "
            "digits, expiry, status (ACTIVE, LOST or CLOSED), limit and available amount in "
            "cents."
        ),
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "list_wallet_transactions",
        "description": (
            "List the customer's wallet purchases, newest first: merchant, amount in cents, "
            "status and, for a declined purchase, the decline code. Optionally only one card "
            "or one status."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "card_id": {"type": "string", "description": "Only this card's purchases"},
                "status": {
                    "type": "string",
                    "enum": TRANSACTION_STATUSES,
                    "description": "Only purchases with this status",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 20,
                    "description": "How many purchases to return (default 10)",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "search_help_articles",
        "description": (
            "Search CardVault Bank's help articles for the bank's rules and how-tos: which "
            "cards can be added to the wallet, what a status or decline reason means, how to "
            "dispute a purchase, what the app and this assistant can do. Returns the 3 "
            "closest article sections with a score (higher is closer). Use it for questions "
            "about policy or how things work, not for the customer's own data."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 300,
                    "description": "The question in plain words, for example 'can a prepaid "
                    "card be added to the wallet'",
                },
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
]

CARD_ID_INPUT = {
    "type": "object",
    "properties": {"card_id": {"type": "string", "description": "The card's card_id"}},
    "required": ["card_id"],
    "additionalProperties": False,
}

# Action tools. The descriptions tell the model the customer will be asked to confirm, so it
# proposes the action instead of asking "are you sure?" in words first.
ACTION_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "remove_card_from_wallet",
        "description": (
            "Remove one of the customer's cards from the checkout wallet. The card itself "
            "stays open. The customer is asked to confirm before anything changes."
        ),
        "input_schema": CARD_ID_INPUT,
    },
    {
        "name": "opt_out_of_wallet",
        "description": (
            "Opt the customer out of the checkout wallet: every card is removed from it. "
            "The customer is asked to confirm before anything changes."
        ),
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "report_card_lost",
        "description": (
            "Report one of the customer's cards lost. The card is blocked at once and cannot "
            "be used again. The customer is asked to confirm before anything changes."
        ),
        "input_schema": CARD_ID_INPUT,
    },
]

ALL_DEFINITIONS = TOOL_DEFINITIONS + ACTION_DEFINITIONS


async def call_bank(base_url: str, path: str, token: str, params: dict | None = None) -> dict:
    """GET a bank customer API as the customer. Errors come back as data for the model."""
    async with http_client.client(base_url) as client:
        response = await client.get(
            path, params=params, headers={"Authorization": f"Bearer {token}"}
        )
    if response.status_code != 200:
        body = response.json() if response.content else {}
        return {"error": body.get("error_code", "BANK_API_ERROR"), "status": response.status_code}
    return response.json()


async def get_wallet_status(token: str) -> dict:
    return await call_bank(ENROLLMENT_URL, "/v1/wallet", token)


async def list_cards(token: str) -> dict:
    return await call_bank(CARD_URL, "/v1/cards", token, {"limit": 100})


async def list_wallet_transactions(
    token: str, card_id: str | None = None, status: str | None = None, limit: int = 10
) -> dict:
    params: dict[str, Any] = {"limit": max(1, min(limit, 20))}
    if card_id:
        params["card_id"] = card_id
    if status:
        params["status"] = status
    return await call_bank(WALLET_TXN_URL, "/v1/wallet/transactions", token, params)


async def search_help_articles(token: str, query: str) -> dict:
    """Help articles are public, so the token is not needed; every tool takes it anyway."""
    query = query.strip()[:300]
    if not query:
        return {"error": "INVALID_TOOL_INPUT", "message": "The query is empty"}
    return {"results": await help_articles.search(query)}


async def change_at_bank(
    method: str, base_url: str, path: str, token: str, idempotency_key: str
) -> dict:
    """POST or DELETE a bank customer API as the customer.

    The ``Idempotency-Key`` makes the change happen at most once: if the same confirmed
    action is sent twice (a retry, a double click), the bank replays its first answer.
    """
    headers = {"Authorization": f"Bearer {token}", "Idempotency-Key": idempotency_key}
    async with http_client.client(base_url) as client:
        response = await client.request(method, path, headers=headers)
    if response.status_code != 200:
        body = response.json() if response.content else {}
        return {"error": body.get("error_code", "BANK_API_ERROR"), "status": response.status_code}
    return response.json()


async def remove_card_from_wallet(token: str, idempotency_key: str, card_id: str) -> dict:
    path = f"/v1/wallet/cards/{card_id}"
    return await change_at_bank("DELETE", ENROLLMENT_URL, path, token, idempotency_key)


async def opt_out_of_wallet(token: str, idempotency_key: str) -> dict:
    path = "/v1/wallet/opt-out"
    return await change_at_bank("POST", ENROLLMENT_URL, path, token, idempotency_key)


async def report_card_lost(token: str, idempotency_key: str, card_id: str) -> dict:
    path = f"/v1/cards/{card_id}/report-lost"
    return await change_at_bank("POST", CARD_URL, path, token, idempotency_key)


TOOL_FUNCTIONS = {
    "get_wallet_status": get_wallet_status,
    "list_cards": list_cards,
    "list_wallet_transactions": list_wallet_transactions,
    "search_help_articles": search_help_articles,
}


ACTION_FUNCTIONS = {
    "remove_card_from_wallet": remove_card_from_wallet,
    "opt_out_of_wallet": opt_out_of_wallet,
    "report_card_lost": report_card_lost,
}

ACTION_WORDS = {
    "remove_card_from_wallet": "Remove your {card} from the wallet",
    "opt_out_of_wallet": "Opt out of the wallet (every card is removed from it)",
    "report_card_lost": "Report your {card} lost (it is blocked at once)",
}


def is_action(name: str) -> bool:
    return name in ACTION_FUNCTIONS


async def describe_action(name: str, tool_input: dict, token: str) -> dict:
    """Check a proposed action and describe it for the Confirm button.

    Returns ``{"summary": "..."}``, or ``{"error": ...}`` when the action cannot go ahead
    (for example a card that is not the customer's), so the customer is never asked to
    confirm something that would fail.
    """
    expected = [] if name == "opt_out_of_wallet" else ["card_id"]
    if sorted(tool_input) != expected:
        return {"error": "INVALID_TOOL_INPUT", "message": f"Unexpected input for {name}"}
    card = ""
    if "card_id" in tool_input:
        found = await call_bank(CARD_URL, f"/v1/cards/{tool_input['card_id']}", token)
        if "error" in found:
            return found
        card = f"{found['product']} card ending {found['last4']}"
    return {"summary": ACTION_WORDS[name].format(card=card)}


async def run_action(name: str, tool_input: dict, token: str, idempotency_key: str) -> dict:
    """Carry out an action the customer confirmed."""
    return await ACTION_FUNCTIONS[name](token, idempotency_key, **tool_input)


async def run_tool(name: str, tool_input: dict, token: str) -> dict:
    """Run the tool the model asked for. An unknown tool or bad input is an error result,
    not an exception, so the model can read it and recover."""
    function = TOOL_FUNCTIONS.get(name)
    if function is None:
        return {"error": "UNKNOWN_TOOL", "message": f"There is no tool called {name}"}
    try:
        return await function(token, **tool_input)
    except TypeError:
        return {"error": "INVALID_TOOL_INPUT", "message": f"Unexpected input for {name}"}
