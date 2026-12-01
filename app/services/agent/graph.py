"""The agent as a LangGraph graph: how one customer message becomes one reply.

Step 1 wrote this loop by hand (git tag ``agent-handwritten``). LangGraph runs the same
loop, but as a **graph**: each step is a function (a *node*), and small routing functions
decide which node runs next. Three things come for free that the hand-written loop lacked:

* **Saved state.** A checkpointer stores the conversation in Postgres after every node,
  keyed by ``thread_id`` (our ``conversation_id``). No more loading and saving messages.
* **Pausing for a human.** ``interrupt()`` stops the graph and saves it; a later request
  resumes it exactly where it stopped. That is the customer's Confirm button.
* **A picture of the flow.** The nodes and edges below *are* the design::

      START -> call_model -> (tools asked?) -> run_tools -> (action?) -> confirm
                   ^              | no              |  read-only             |
                   |              v                 v                        |
                   |             END          call_model  <------------------+

Rules that must hold are enforced here, in code, never left to the prompt: an action tool
never runs before the customer confirms, a turn makes at most ``MAX_TOOL_CALLS`` calls, and
every tool result reaches the model labelled as data (``safety.as_data``).
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import Command, interrupt

from services.agent import safety, tools, tracing
from services.agent.llm import cost_usd
from services.agent.prompts import SYSTEM_PROMPT
from shared import bugs

MAX_TOOL_CALLS = 8
LIMIT_REPLY = "Sorry, I could not finish looking that up. Please try a simpler question."
REFUSAL_REPLY = "Sorry, I can't help with that request."
NO_ANSWER_REPLY = "Sorry, I don't have an answer for that. Please try asking another way."
DECLINED = {"declined": True, "message": "The customer chose not to go ahead. Nothing changed."}


class State(MessagesState):
    """What the checkpointer saves for each conversation, after every node.

    ``messages`` (from ``MessagesState``) is the whole conversation; a node that returns
    ``{"messages": [...]}`` *adds* to it. The other fields are replaced when a node returns
    them.
    """

    tool_calls: int  # tool calls so far in this turn
    steps: list[dict]  # the trace: one entry per model call and per tool call
    pending: dict | None  # an action waiting for the customer's Confirm


@dataclass
class Context:
    """Per-request values the nodes need but that must never be saved in the checkpoint."""

    model: BaseChatModel
    token: str  # the customer's access token, passed on to the bank APIs


def summarise(result: dict) -> str:
    """A short version of a tool result for the trace (the model gets the full result)."""
    if "error" in result:
        return f"error {result['error']}"
    if result.get("declined"):
        return "declined"
    if "results" in result:
        return "articles: " + ", ".join(r["article_id"] for r in result["results"])
    if "items" in result:
        return f"{len(result['items'])} items"
    if "cards" in result:
        return f"{len(result['cards'])} cards"
    return "ok"


def elapsed_ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)


def tool_limit() -> int:
    if bugs.enabled("BUG_AGENT_TOOL_LIMIT_IGNORED"):
        return 10_000
    return MAX_TOOL_CALLS


# --- Nodes: each takes the state and returns the fields it changes ----------------------


async def call_model(state: State, runtime: Runtime[Context]) -> dict:
    model = runtime.context.model.bind_tools(tools.ALL_DEFINITIONS)
    started = time.monotonic()
    response = await model.ainvoke([SystemMessage(SYSTEM_PROMPT), *state["messages"]])
    usage = response.usage_metadata or {}
    step = {
        "type": "model_call",
        "stop_reason": response.response_metadata.get("stop_reason"),
        "input_tokens": usage.get("input_tokens", 0),
        "output_tokens": usage.get("output_tokens", 0),
        "latency_ms": elapsed_ms(started),
    }
    return {"messages": [response], "steps": state["steps"] + [step]}


async def run_tools(state: State, runtime: Runtime[Context]) -> dict:
    """Run the read-only tools the model asked for. An action tool is only checked and
    described here; it becomes ``pending`` and waits for the customer in ``confirm``."""
    results: list[Any] = []
    steps = list(state["steps"])
    count = state["tool_calls"]
    pending = None
    token = runtime.context.token
    for call in state["messages"][-1].tool_calls:
        async with tracing.tool_span(call["name"], call["args"]) as span:
            count += 1
            started = time.monotonic()
            if count > tool_limit():
                result = {"error": "TOOL_LIMIT_REACHED"}
            elif tools.is_action(call["name"]) and bugs.enabled("BUG_AGENT_ACTION_WITHOUT_CONFIRM"):
                result = await tools.run_action(call["name"], call["args"], token, call["id"])
            elif tools.is_action(call["name"]):
                if pending is not None:
                    result = {"error": "ONE_ACTION_AT_A_TIME", "message": "One action at a time."}
                else:
                    result = await tools.describe_action(call["name"], call["args"], token)
                    if "error" not in result:
                        pending = {
                            "tool_call_id": call["id"],
                            "tool": call["name"],
                            "input": call["args"],
                            "summary": result["summary"],
                        }
                        steps.append(
                            {
                                "type": "action_proposed",
                                "name": call["name"],
                                "input": call["args"],
                                "summary": result["summary"],
                                "latency_ms": elapsed_ms(started),
                            }
                        )
                        span["output"] = result
                        continue  # its tool result is added after the customer answers
            else:
                result = await tools.run_tool(call["name"], call["args"], token)
            span["output"] = result
        step = {
            "type": "tool_call",
            "name": call["name"],
            "input": call["args"],
            "result": summarise(result),
            "latency_ms": elapsed_ms(started),
        }
        if "results" in result:  # a help search: keep what it found, for citations and evals
            step["articles"] = [
                {"article_id": r["article_id"], "title": r["title"], "score": r["score"]}
                for r in result["results"]
            ]
        steps.append(step)
        results.append(ToolMessage(safety.as_data(call["name"], result), tool_call_id=call["id"]))

    if count > tool_limit():
        # Stop the turn. Every tool request still gets a result, and the conversation
        # ends with an assistant message, so the next turn can carry on normally.
        if pending is not None:
            limit = safety.as_data(pending["tool"], {"error": "TOOL_LIMIT_REACHED"})
            results.append(ToolMessage(limit, tool_call_id=pending["tool_call_id"]))
            pending = None
        results.append(AIMessage(LIMIT_REPLY))
    return {"messages": results, "steps": steps, "tool_calls": count, "pending": pending}


async def confirm(state: State, runtime: Runtime[Context]) -> dict:
    """Pause until the customer answers, then carry out the action or record the no.

    ``interrupt()`` saves the graph and stops it. ``POST /v1/chat/confirm`` resumes it with
    ``{"confirmed": true|false}``, which ``interrupt()`` then returns. (On resume LangGraph
    runs this node again from the top, so nothing before ``interrupt()`` may change data.)
    """
    pending = state["pending"]
    answer = interrupt({"tool": pending["tool"], "summary": pending["summary"]})
    started = time.monotonic()
    async with tracing.tool_span(pending["tool"], pending["input"]) as span:
        if answer.get("confirmed"):
            # The tool call id is the Idempotency-Key: the bank applies this action at most once.
            done = await tools.run_action(
                pending["tool"], pending["input"], runtime.context.token, pending["tool_call_id"]
            )
            # Tell the model the pause it caused is over, so it reports the outcome instead of
            # wondering why the change happened without a confirmation step.
            result = {"confirmed_by_customer": True, **done}
        else:
            result = DECLINED
        span["output"] = result
    step = {
        "type": "tool_call",
        "name": pending["tool"],
        "input": pending["input"],
        "confirmed": bool(answer.get("confirmed")),
        "result": summarise(result),
        "latency_ms": elapsed_ms(started),
    }
    content = safety.as_data(pending["tool"], result)
    message = ToolMessage(content, tool_call_id=pending["tool_call_id"])
    return {"messages": [message], "steps": state["steps"] + [step], "pending": None}


# --- Routing: which node runs next ------------------------------------------------------


def after_model(state: State) -> str:
    last = state["messages"][-1]
    if last.response_metadata.get("stop_reason") == "refusal" or not last.tool_calls:
        return END  # the model answered (or refused): the turn is done
    return "run_tools"


def after_tools(state: State) -> str:
    if state["tool_calls"] > tool_limit():
        return END
    if state["pending"] is not None:
        return "confirm"
    return "call_model"


def build_graph(checkpointer: Any):
    builder = StateGraph(State, context_schema=Context)
    builder.add_node("call_model", call_model)
    builder.add_node("run_tools", run_tools)
    builder.add_node("confirm", confirm)
    builder.add_edge(START, "call_model")
    builder.add_conditional_edges("call_model", after_model, ["run_tools", END])
    builder.add_conditional_edges("run_tools", after_tools, ["confirm", "call_model", END])
    builder.add_edge("confirm", "call_model")
    return builder.compile(checkpointer=checkpointer)


# --- One request: run the graph and read the result -------------------------------------


@dataclass
class Turn:
    """The result of one request: the reply, a pending action (if the graph paused) and
    the trace of what ran during this request."""

    reply: str
    pending: dict | None
    steps: list[dict] = field(default_factory=list)

    def trace(self, model: str, latency_ms: int) -> dict[str, Any]:
        input_tokens = sum(s.get("input_tokens", 0) for s in self.steps)
        output_tokens = sum(s.get("output_tokens", 0) for s in self.steps)
        return {
            "model": model,
            "steps": self.steps,
            "tool_calls": sum(1 for s in self.steps if s["type"] != "model_call"),
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cost_usd": cost_usd(model, input_tokens, output_tokens),
            "latency_ms": latency_ms,
            "pending_action": self.pending,
        }


def config_for(conversation_id: uuid.UUID) -> dict:
    return {"configurable": {"thread_id": str(conversation_id)}}


async def pending_action(graph: Any, conversation_id: uuid.UUID) -> dict | None:
    """The action this conversation is waiting to have confirmed, if any."""
    snapshot = await graph.aget_state(config_for(conversation_id))
    if not snapshot.next:  # the graph is not paused
        return None
    return snapshot.values.get("pending")


async def run_turn(
    graph: Any,
    conversation_id: uuid.UUID,
    context: Context,
    message: str | None = None,
    confirmed: bool | None = None,
    callbacks: list | None = None,
    metadata: dict | None = None,
) -> Turn:
    """Send a new customer message, or resume a paused graph with the customer's answer.

    ``callbacks`` and ``metadata`` are for tracing (see ``tracing.py``): LangGraph reports
    every node, model call and tool step of this run to the callbacks.
    """
    config = config_for(conversation_id)
    if message is not None:
        start: Any = {
            "messages": [HumanMessage(message)],
            "tool_calls": 0,
            "steps": [],
            "pending": None,
        }
        steps_before = 0
    else:
        start = Command(resume={"confirmed": confirmed})
        steps_before = len((await graph.aget_state(config)).values["steps"])

    run_config = {**config, "callbacks": callbacks or [], "metadata": metadata or {}}
    await graph.ainvoke(start, run_config, context=context)

    snapshot = await graph.aget_state(config)
    values = snapshot.values
    steps = values["steps"][steps_before:]
    # The newest assistant message (tool results may come after it).
    last = next(m for m in reversed(values["messages"]) if isinstance(m, AIMessage))
    if snapshot.next:  # paused at confirm
        pending = values["pending"]
        reply = last.text or f"Please confirm: {pending['summary']}."
        return Turn(reply=reply, pending=pending, steps=steps)
    if last.response_metadata.get("stop_reason") == "refusal":
        return Turn(reply=REFUSAL_REPLY, pending=None, steps=steps)
    return Turn(reply=last.text or NO_ANSWER_REPLY, pending=None, steps=steps)
