"""The per-customer daily limit on chat turns: a cost guard for a public server.

Every turn calls the model, and every model call costs money. ``AGENT_DAILY_TURN_LIMIT``
caps how many turns one customer can have in a business day (the date of ``clock.now()``,
in UTC). 0, the default, means no limit, because local runs, CI and evals send many turns
as the same demo customers; the stage server sets it.

Only a new message is refused. A Confirm or Cancel answer always goes through, so an
action the customer started can always finish; it still counts, because it calls the
model too. Two messages sent at the same moment can both pass the check, so a customer
can go one or two turns over: close enough for a cost guard.
"""

from __future__ import annotations

import os
import uuid
from datetime import datetime, time

import sqlalchemy as sa

from services.agent.models import turns
from shared import clock

_test_override: int | None = None  # set by PUT /test/daily-limit, cleared on reset


def daily_turn_limit() -> int:
    """Turns allowed per customer per day; 0 means no limit."""
    if _test_override is not None:
        return _test_override
    return int(os.environ.get("AGENT_DAILY_TURN_LIMIT", "0"))


def set_test_override(turns_per_day: int | None) -> None:
    """Tests change the limit at run time; None goes back to the configured value."""
    global _test_override
    _test_override = turns_per_day


async def turns_today(session, customer_id: uuid.UUID) -> int:
    """How many turns the customer has had since midnight UTC, business time."""
    now = clock.now()
    start_of_day = datetime.combine(now.date(), time.min, tzinfo=now.tzinfo)
    return await session.scalar(
        sa.select(sa.func.count())
        .select_from(turns)
        .where(turns.c.customer_id == customer_id, turns.c.created_at >= start_of_day)
    )
