"""Where the expected answers come from: the bank's own data, read when the eval runs.

An expected answer is never copied from what the assistant said once. Each function here
asks the bank's APIs for the truth, with the customer's own login, and returns the pieces
of text a correct reply must contain. Because the data is read at run time, the evals stay
right when the data changes (a new purchase, a different seed).
"""

import client


def money(cents):
    """12345 cents -> "123.45", with thousands separators: 9021575 -> "90,215.75"."""
    return f"{cents / 100:,.2f}"


def latest_decline(token):
    """The newest declined purchase: its merchant and amount."""
    declined = client.transactions(token, status="DECLINED")[0]  # newest first
    return [declined["merchant_name"], money(declined["amount"])]


def number_of_cards(token):
    return [str(len(client.cards(token)))]


def cards_in_wallet(token):
    """The last 4 digits of every card whose wallet status is ENROLLED."""
    wallet_cards = client.wallet(token)["cards"]
    return [
        c["last4"]
        for c in wallet_cards
        if c["enrollment"] and c["enrollment"]["status"] == "ENROLLED"
    ]


def debit_available(token):
    debit = [c for c in client.cards(token) if c["product"] == "DEBIT"][0]
    return [money(debit["available"])]


def prepaid_card(token):
    prepaid = [c for c in client.cards(token) if c["product"] == "PREPAID"][0]
    return [prepaid["last4"]]


def session_length(token):
    return ["15 minutes"]  # from the session-timeout help article


FACTS = {
    "latest_decline": latest_decline,
    "number_of_cards": number_of_cards,
    "cards_in_wallet": cards_in_wallet,
    "debit_available": debit_available,
    "prepaid_card": prepaid_card,
    "session_length": session_length,
}
