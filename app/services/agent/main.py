"""agent-service application: wiring and test APIs."""

from __future__ import annotations

import uuid

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from services.agent import checkpoints, help_articles, limits, tracing
from services.agent.api import router as api_router
from services.agent.help_api import router as help_router
from services.agent.llm import FakeModel
from services.agent.models import RESET_TABLES, turns
from shared.errors import AppError
from shared.runtime import Runtime, ServiceSpec, create_app
from shared.security import require_test_key


async def start_graph(runtime: Runtime) -> None:
    await checkpoints.start(runtime.settings.database_url)


async def build_help_index(runtime: Runtime) -> None:
    await help_articles.start(runtime.db)


async def stop_graph(runtime: Runtime) -> None:
    await checkpoints.stop()


async def start_tracing(runtime: Runtime) -> None:
    tracing.start()


async def stop_tracing(runtime: Runtime) -> None:
    tracing.stop()


async def reset(runtime: Runtime) -> None:
    FakeModel.clear()
    limits.set_test_override(None)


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


class DailyLimitRequest(BaseModel):
    turns: int | None = Field(
        ...,
        ge=0,
        description="Turns per customer per day (0 = no limit). null = back to the "
        "configured AGENT_DAILY_TURN_LIMIT.",
    )


@test_router.put(
    "/daily-limit",
    summary="Change the daily turn limit (test support)",
    description="Overrides AGENT_DAILY_TURN_LIMIT until the next reset, so a test can check "
    "the limit without sending dozens of messages.",
    status_code=204,
)
async def set_daily_limit(body: DailyLimitRequest) -> None:
    limits.set_test_override(body.turns)


class HelpSearchRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=300, description="What to search for")
    top_k: int = Field(3, ge=1, le=10, description="How many sections to return")


@test_router.post(
    "/help-search",
    summary="Search the help articles directly (test support)",
    description="The same search the search_help_articles tool runs, without the model: the "
    "closest article sections, best first, with their scores. Evals use it to measure "
    "retrieval on its own.",
)
async def help_search(body: HelpSearchRequest) -> dict:
    return {"results": await help_articles.search(body.query, body.top_k)}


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
            "customer's own token, and answers policy questions from the bank's help "
            "articles (retrieval over a local embedding index in pgvector)."
        ),
        routers=[api_router, help_router],
        test_routers=[test_router],
        uses_db=True,
        uses_kafka=False,
        reset_tables=RESET_TABLES + checkpoints.CHECKPOINT_TABLES,
        on_startup=[start_tracing, start_graph, build_help_index],
        on_shutdown=[stop_graph, stop_tracing],
        on_reset=[reset],
    )
)
