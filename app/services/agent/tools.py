"""The assistant's tools: what the model may ask agent-service to do.

Each tool has two halves:

* a **definition** (name, description, JSON Schema of its input) that is sent to the model,
  so it knows the tool exists and how to call it;
* a **function** that agent-service runs when the model asks for the tool. It calls one of
  the bank's customer APIs with the customer's own access token.

The model never supplies a customer id. Every bank API reads the customer from the token,
so the assistant can only ever see the signed-in customer's own data.

Step 1 has read-only tools only. Tools that change something (remove a card from the
wallet, opt out, report a card lost) come with the confirmation step.
"""

from __future__ import annotations

import os
from typing import Any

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
]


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


TOOL_FUNCTIONS = {
    "get_wallet_status": get_wallet_status,
    "list_cards": list_cards,
    "list_wallet_transactions": list_wallet_transactions,
}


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
