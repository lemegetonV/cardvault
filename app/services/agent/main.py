"""agent-service application: wiring and test APIs."""

from __future__ import annotations

import uuid

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from services.agent import checkpoints
from services.agent.api import router as api_router
from services.agent.llm import FakeModel
from services.agent.models import RESET_TABLES, turns
from shared.errors import AppError
from shared.runtime import Runtime, ServiceSpec, create_app
from shared.security import require_test_key


async def start_graph(runtime: Runtime) -> None:
    await checkpoints.start(runtime.settings.database_url)


async def stop_graph(runtime: Runtime) -> None:
    await checkpoints.stop()


async def reset(runtime: Runtime) -> None:
    FakeModel.clear()


test_router = APIRouter(
    prefix="/test", tags=["test-support"], dependencies=[Depends(require_test_key)]
)


class FakeModelRequest(BaseModel):
    customer_id: uuid.UUID = Field(..., description="Whose chat turns use these replies")
    replies: list[dict] = Field(
        ...,
        description='Replies in order: {"text": "..."} or {"tool": "list_cards", "input": {}}',
    )


@test_router.post(
    "/fake-model",
    summary="Queue fake model replies (test support)",
    description="Used when the service runs with the fake model (no ANTHROPIC_API_KEY, or "
    "ANTHROPIC_MODEL=fake). The customer's next model calls return these replies in order.",
    status_code=204,
)
async def queue_fake_replies(body: FakeModelRequest) -> None:
    for reply in body.replies:
        if not ("text" in reply or "tool" in reply):
            raise AppError(422, "VALIDATION_ERROR", 'Each reply needs "text" or "tool"')
    FakeModel.queue(body.customer_id, body.replies)


@test_router.get(
    "/conversations/{conversation_id}/trace",
    summary="Read a conversation's traces (test support)",
    description="Every turn of the conversation, oldest first: the customer's message, the "
    "reply, and the trace (model calls, tool calls with their inputs, tokens, cost, latency).",
)
async def conversation_trace(conversation_id: uuid.UUID, request: Request) -> dict:
    db = request.app.state.runtime.db
    async with db.session() as s:
        rows = (
            await s.execute(
                sa.select(turns)
                .where(turns.c.conversation_id == conversation_id)
                .order_by(turns.c.created_at, turns.c.trace_id)
            )
        ).all()
    if not rows:
        raise AppError(404, "CONVERSATION_NOT_FOUND", "Conversation not found")
    return {
        "conversation_id": conversation_id,
        "customer_id": rows[0].customer_id,
        "turns": [
            {
                "trace_id": r.trace_id,
                "user_message": r.user_message,
                "reply": r.reply,
                **r.trace,
            }
            for r in rows
        ],
    }


app = create_app(
    ServiceSpec(
        name="agent",
        title="CardVault agent-service",
        description=(
            "The CardVault Bank support assistant: customers ask about their cards, wallet "
            "and wallet purchases in plain language, and can ask it to remove a card from the "
            "wallet, opt out of the wallet or report a card lost (only after they confirm). "
            "An AI model answers, using tools that call the bank's customer APIs with the "
            "customer's own token."
        ),
        routers=[api_router],
        test_routers=[test_router],
        uses_db=True,
        uses_kafka=False,
        reset_tables=RESET_TABLES + checkpoints.CHECKPOINT_TABLES,
        on_startup=[start_graph],
        on_shutdown=[stop_graph],
        on_reset=[reset],
    )
)
