"""agent-service customer API: chat with the CardVault support assistant."""

from __future__ import annotations

import time
import uuid

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from services.agent import llm
from services.agent.agent import run_turn
from services.agent.models import conversations, messages, turns
from shared import clock
from shared.errors import AppError, ErrorBody
from shared.security import Customer, bearer_token, require_customer

router = APIRouter(prefix="/v1/chat", tags=["chat"])

ERRORS = {401: {"model": ErrorBody}, 404: {"model": ErrorBody}, 422: {"model": ErrorBody}}


class ChatRequest(BaseModel):
    conversation_id: uuid.UUID | None = Field(
        None, description="Continue this conversation. Leave it out to start a new one."
    )
    message: str = Field(..., min_length=1, max_length=2000, description="What the customer typed")


class ChatReply(BaseModel):
    conversation_id: uuid.UUID = Field(..., description="Send it back to continue the chat")
    reply: str = Field(..., description="The assistant's answer")
    trace_id: uuid.UUID = Field(..., description="Identifies this turn's trace")


def _db(request: Request):
    return request.app.state.runtime.db


async def load_history(s, conversation_id: uuid.UUID) -> list[dict]:
    rows = (
        await s.execute(
            sa.select(messages.c.role, messages.c.content)
            .where(messages.c.conversation_id == conversation_id)
            .order_by(messages.c.message_id)
        )
    ).all()
    return [{"role": row.role, "content": row.content} for row in rows]


async def own_conversation(s, conversation_id: uuid.UUID, customer: Customer) -> None:
    owner = await s.scalar(
        sa.select(conversations.c.customer_id).where(
            conversations.c.conversation_id == conversation_id
        )
    )
    if owner != customer.customer_id:  # someone else's, or none: the same 404
        raise AppError(404, "CONVERSATION_NOT_FOUND", "Conversation not found")


@router.post(
    "",
    summary="Send a message to the support assistant",
    description="Starts a conversation (no `conversation_id`) or continues one. The "
    "assistant looks up the customer's own cards, wallet and wallet purchases with the "
    "customer's token, and answers in plain language. Each call is one turn; its trace "
    "(model calls, tool calls, tokens, cost, latency) is stored under `trace_id`.",
    response_model=ChatReply,
    responses=ERRORS,
)
async def chat(
    body: ChatRequest, request: Request, customer: Customer = Depends(require_customer)
) -> ChatReply:
    db = _db(request)
    if body.conversation_id is None:
        conversation_id = uuid.uuid4()
        async with db.transaction() as s:
            await s.execute(
                conversations.insert().values(
                    conversation_id=conversation_id,
                    customer_id=customer.customer_id,
                    created_at=clock.now(),
                )
            )
        history: list[dict] = []
    else:
        conversation_id = body.conversation_id
        async with db.session() as s:
            await own_conversation(s, conversation_id, customer)
            history = await load_history(s, conversation_id)

    model = llm.get_model(customer.customer_id)
    started = time.monotonic()
    turn = await run_turn(model, history, body.message, bearer_token(request) or "")
    latency_ms = int((time.monotonic() - started) * 1000)

    trace_id = uuid.uuid4()
    now = clock.now()
    async with db.transaction() as s:
        await s.execute(
            messages.insert(),
            [
                {
                    "conversation_id": conversation_id,
                    "role": m["role"],
                    "content": m["content"],
                    "created_at": now,
                }
                for m in turn.new_messages
            ],
        )
        await s.execute(
            turns.insert().values(
                trace_id=trace_id,
                conversation_id=conversation_id,
                customer_id=customer.customer_id,
                user_message=body.message,
                reply=turn.reply,
                model=model.model,
                trace=turn.trace(model.model, latency_ms),
                created_at=now,
            )
        )
    return ChatReply(conversation_id=conversation_id, reply=turn.reply, trace_id=trace_id)
