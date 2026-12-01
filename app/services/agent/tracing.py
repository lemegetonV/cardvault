"""Langfuse tracing: every turn's model calls and tool calls, sent to Langfuse when it is set up.

The ``turns`` table already keeps our own trace of each request (see ``graph.Turn.trace``).
Langfuse adds a web UI over the same information, across all conversations: the whole
graph run as a tree, every prompt and reply the model saw, token counts, latency, and
filters by conversation or customer.

It is **off unless both keys are set** (``LANGFUSE_PUBLIC_KEY`` and ``LANGFUSE_SECRET_KEY``,
plus ``LANGFUSE_BASE_URL``), so local runs, smoke and CI send nothing anywhere.

How it connects: LangGraph and LangChain report every run, model call and tool step to
"callbacks". Langfuse's ``CallbackHandler`` is one; we pass it in the graph's config for
each request. Its trace id is our own ``trace_id`` (a UUID written as 32 hex characters),
so a ``turns`` row and its Langfuse trace share one id.

Card data never leaves: a ``mask`` function runs the same filter as the replies
(``safety.mask_card_data``) over everything before it is sent.
"""

from __future__ import annotations

import json
import logging
import os
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from langchain_core.callbacks.manager import AsyncCallbackManager
from langgraph.config import get_config

from services.agent import safety

log = logging.getLogger(__name__)

_client: Any = None  # the Langfuse client, once started


def configured() -> bool:
    return bool(os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY"))


def mask(*, data: Any, **kwargs: Any) -> Any:
    """Hide card numbers and tokens in anything sent to Langfuse, however deeply nested."""
    if isinstance(data, str):
        return safety.mask_card_data(data)[0]
    if isinstance(data, dict):
        return {key: mask(data=value) for key, value in data.items()}
    if isinstance(data, list | tuple):
        return [mask(data=value) for value in data]
    return data


def start() -> None:
    """Create the Langfuse client at service start-up, if the keys are set."""
    global _client
    if not configured():
        log.info("langfuse tracing off (no keys)")
        return
    from langfuse import Langfuse, is_langfuse_span  # imported only when used

    # Export only Langfuse's own spans. The Anthropic SDK also creates an OpenTelemetry span
    # for every API call; by default Langfuse would send each one as a separate, second
    # trace ("anthropic.messages.create"), so every model call would appear twice.
    _client = Langfuse(mask=mask, should_export_span=is_langfuse_span)
    log.info("langfuse tracing on")


def stop() -> None:
    """Send any traces still queued before the service exits."""
    if _client is not None:
        _client.flush()


def langfuse_trace_id(trace_id: uuid.UUID) -> str:
    """Our trace id in Langfuse's format: 32 lowercase hex characters."""
    return trace_id.hex


def callbacks(trace_id: uuid.UUID) -> list:
    """The callback handlers for one request: Langfuse's, or none when tracing is off."""
    if _client is None:
        return []
    from langfuse.langchain import CallbackHandler

    return [CallbackHandler(trace_context={"trace_id": langfuse_trace_id(trace_id)})]


def metadata(name: str, conversation_id: uuid.UUID, customer_id: uuid.UUID, model: str) -> dict:
    """Trace attributes Langfuse reads from the run's metadata: a conversation is a
    Langfuse *session*, a customer a *user*, so both can be filtered on."""
    return {
        "langfuse_trace_name": name,
        "langfuse_session_id": str(conversation_id),
        "langfuse_user_id": str(customer_id),
        "langfuse_tags": ["support-assistant", model],
    }


@asynccontextmanager
async def tool_span(name: str, args: dict) -> AsyncIterator[dict]:
    """Report one tool call as its own step, named after the tool, inside the current node.

    Our tools are plain functions called from the ``run_tools`` node, so LangGraph only sees
    the node. This tells the run's callbacks "tool <name> started with <args>" and, at the
    end, what it returned; Langfuse then shows e.g. ``list_wallet_transactions`` as a TOOL
    step with its input and output. Set ``span["output"]`` inside the block. When tracing
    is off the run has no callbacks and this does nothing.
    """
    callbacks = get_config().get("callbacks")
    manager = AsyncCallbackManager.configure(inheritable_callbacks=callbacks)
    run = await manager.on_tool_start({"name": name}, json.dumps(args), inputs=args)
    span: dict = {"output": None}
    try:
        yield span
    except BaseException as error:
        await run.on_tool_error(error)
        raise
    await run.on_tool_end(span["output"])


def enabled() -> bool:
    return _client is not None
