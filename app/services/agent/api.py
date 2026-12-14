"""agent-service customer API: chat with the CardVault support assistant."""

from __future__ import annotations

import logging
import time
import uuid

import anthropic
import sqlalchemy as sa
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from services.agent import help_articles, limits, llm, safety, tracing
from services.agent.checkpoints import get_graph
from services.agent.graph import Context, Turn, pending_action, run_turn
from services.agent.models import conversations, turns
from shared import bugs, clock
from shared.errors import AppError, ErrorBody
from shared.security import Customer, bearer_token, require_customer

log = logging.getLogger(__name__)

router = APIRouter(prefix="/v1/chat", tags=["chat"])

ERRORS = {
    401: {"model": ErrorBody},
    404: {"model": ErrorBody},
    409: {"model": ErrorBody},
    422: {"model": ErrorBody},
    429: {"model": ErrorBody},
    503: {"model": ErrorBody},
}


class ChatRequest(BaseModel):
    conversation_id: uuid.UUID | None = Field(
        None, description="Continue this conversation. Leave it out to start a new one."
    )
    message: str = Field(..., min_length=1, max_length=2000, description="What the customer typed")


class ConfirmRequest(BaseModel):
    conversation_id: uuid.UUID = Field(..., description="The conversation with the pending action")
    confirm: bool = Field(..., description="true: go ahead. false: do not change anything.")


class PendingAction(BaseModel):
    tool: str = Field(..., description="The action the assistant proposed")
    summary: str = Field(..., description="What will happen, in words, for the Confirm button")


class Source(BaseModel):
    article_id: str = Field(..., description="The help article's id")
    title: str = Field(..., description="The help article's title")


class ChatReply(BaseModel):
    conversation_id: uuid.UUID = Field(..., description="Send it back to continue the chat")
    reply: str = Field(..., description="The assistant's answer")
    trace_id: uuid.UUID = Field(..., description="Identifies this turn's trace")
    pending_action: PendingAction | None = Field(
        None,
        description="Set when the assistant proposes an action. Nothing changes until the "
        "customer answers with POST /v1/chat/confirm.",
    )
    sources: list[Source] = Field(
        default_factory=list,
        description="Help articles the answer is based on: those this turn's help search "
        "found and the reply names.",
    )


def _db(request: Request):
    return request.app.state.runtime.db


async def own_conversation(request: Request, conversation_id: uuid.UUID, customer: Customer):
    async with _db(request).session() as s:
        owner = await s.scalar(
            sa.select(conversations.c.customer_id).where(
                conversations.c.conversation_id == conversation_id
            )
        )
    if owner != customer.customer_id:  # someone else's, or none: the same 404
        raise AppError(404, "CONVERSATION_NOT_FOUND", "Conversation not found")


async def check_daily_limit(request: Request, customer: Customer) -> None:
    """Refuse a new message once the customer has used today's turns (see limits.py)."""
    limit = limits.daily_turn_limit()
    if not limit:
        return
    async with _db(request).session() as s:
        used = await limits.turns_today(s, customer.customer_id)
    if used >= limit:
        raise AppError(
            429,
            "DAILY_LIMIT_REACHED",
            f"You have used today's {limit} messages to the assistant. Please try again tomorrow.",
        )


async def run_and_save(
    request: Request,
    customer: Customer,
    conversation_id: uuid.UUID,
    user_message: str,
    message: str | None = None,
    confirmed: bool | None = None,
) -> ChatReply:
    """Run one turn of the graph, store its trace, and build the reply."""
    model = llm.get_model(customer.customer_id)
    model_name = llm.model_name()
    context = Context(model=model, token=bearer_token(request) or "")
    trace_id = uuid.uuid4()  # also the Langfuse trace id, when tracing is on
    name = "chat" if message is not None else "confirm"
    started = time.monotonic()
    try:
        turn: Turn = await run_turn(
            get_graph(),
            conversation_id,
            context,
            message,
            confirmed,
            callbacks=tracing.callbacks(trace_id),
            metadata=tracing.metadata(name, conversation_id, customer.customer_id, model_name),
        )
    except anthropic.APIError as error:
        # Claude's API refused or failed (bad key, no credit, overloaded, timeout). The
        # customer gets a clear 503; the details stay in our log.
        log.warning("model call failed: %s %s", type(error).__name__, error)
        raise AppError(
            503,
            "ASSISTANT_UNAVAILABLE",
            "The assistant is unavailable right now. Please try again later.",
        ) from error
    latency_ms = int((time.monotonic() - started) * 1000)

    # The output filter: no card number or token reaches the customer, whatever the model wrote.
    reply, masked = turn.reply, 0
    if not bugs.enabled("BUG_AGENT_REPLY_NOT_MASKED"):
        reply, masked = safety.mask_card_data(turn.reply)

    trace = turn.trace(model_name, latency_ms)
    trace["output_filter"] = {"masked": masked}
    sources = help_articles.cited(reply, turn.steps)
    trace["sources"] = sources
    trace["langfuse_trace_id"] = tracing.langfuse_trace_id(trace_id) if tracing.enabled() else None
    async with _db(request).transaction() as s:
        await s.execute(
            turns.insert().values(
                trace_id=trace_id,
                conversation_id=conversation_id,
                customer_id=customer.customer_id,
                user_message=user_message,
                reply=reply,
                model=model_name,
                trace=trace,
                created_at=clock.now(),
            )
        )
    pending = None
    if turn.pending is not None:
        pending = PendingAction(tool=turn.pending["tool"], summary=turn.pending["summary"])
    return ChatReply(
        conversation_id=conversation_id,
        reply=reply,
        trace_id=trace_id,
        pending_action=pending,
        sources=[Source(**source) for source in sources],
    )


@router.post(
    "",
    summary="Send a message to the support assistant",
    description="Starts a conversation (no `conversation_id`) or continues one. The "
    "assistant looks up the customer's own cards, wallet and wallet purchases with the "
    "customer's token, and answers in plain language. When it proposes an action (remove a "
    "card from the wallet, opt out of the wallet, report a card lost) the reply has a "
    "`pending_action` and nothing changes until `POST /v1/chat/confirm`. While an action "
    "is pending, a new message returns 409 `ACTION_PENDING`. Each call is one turn; its "
    "trace is stored under `trace_id`. When the server sets a daily limit on turns per "
    "customer, a message over it returns 429 `DAILY_LIMIT_REACHED`.",
    response_model=ChatReply,
    responses=ERRORS,
)
async def chat(
    body: ChatRequest, request: Request, customer: Customer = Depends(require_customer)
) -> ChatReply:
    await check_daily_limit(request, customer)
    if body.conversation_id is None:
        conversation_id = uuid.uuid4()
        async with _db(request).transaction() as s:
            await s.execute(
                conversations.insert().values(
                    conversation_id=conversation_id,
                    customer_id=customer.customer_id,
                    created_at=clock.now(),
                )
            )
    else:
        conversation_id = body.conversation_id
        await own_conversation(request, conversation_id, customer)
        if await pending_action(get_graph(), conversation_id) is not None:
            raise AppError(409, "ACTION_PENDING", "Confirm or cancel the pending action first")
    # A card number the customer typed is hidden before the model or the database sees it.
    message, _ = safety.mask_card_data(body.message)
    return await run_and_save(request, customer, conversation_id, message, message=message)


@router.post(
    "/confirm",
    summary="Confirm or cancel the action the assistant proposed",
    description="Resumes the paused conversation. With `confirm: true` the action runs "
    "(with the customer's token, at most once); with `false` nothing changes. The assistant "
    "then replies. 409 `NO_PENDING_ACTION` if the conversation is not waiting for an answer.",
    response_model=ChatReply,
    responses=ERRORS,
)
async def confirm(
    body: ConfirmRequest, request: Request, customer: Customer = Depends(require_customer)
) -> ChatReply:
    if not bugs.enabled("BUG_AGENT_CONFIRM_ANY_CONVERSATION"):
        await own_conversation(request, body.conversation_id, customer)
    pending = await pending_action(get_graph(), body.conversation_id)
    if pending is None:
        raise AppError(409, "NO_PENDING_ACTION", "There is no action waiting for an answer")
    words = "Confirmed" if body.confirm else "Cancelled"
    return await run_and_save(
        request,
        customer,
        body.conversation_id,
        f"[{words}: {pending['summary']}]",
        confirmed=body.confirm,
    )
