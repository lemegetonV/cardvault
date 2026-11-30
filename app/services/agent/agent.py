"""The agent loop: how one customer message becomes one reply.

1. Send the conversation so far, plus the tool definitions, to the model.
2. If the model answers with text, that is the reply: stop.
3. If the model asks for tools, run each one, send the results back, and go to 1.

A turn may use at most ``MAX_TOOL_CALLS`` tool calls, so a confused model cannot loop
forever (or run up a bill). Every model call and tool call is written to the trace.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any

from services.agent import tools
from services.agent.llm import ClaudeModel, FakeModel, cost_usd
from services.agent.prompts import SYSTEM_PROMPT

MAX_TOOL_CALLS = 8
LIMIT_REPLY = "Sorry, I could not finish looking that up. Please try a simpler question."
REFUSAL_REPLY = "Sorry, I can't help with that request."
NO_ANSWER_REPLY = "Sorry, I don't have an answer for that. Please try asking another way."


@dataclass
class Turn:
    """The result of one turn: the reply, the new messages to store, and the trace."""

    reply: str = ""
    new_messages: list[dict[str, Any]] = field(default_factory=list)
    steps: list[dict[str, Any]] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0

    def trace(self, model: str, latency_ms: int) -> dict[str, Any]:
        return {
            "model": model,
            "steps": self.steps,
            "tool_calls": sum(1 for s in self.steps if s["type"] == "tool_call"),
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "cost_usd": cost_usd(model, self.input_tokens, self.output_tokens),
            "latency_ms": latency_ms,
        }


def text_of(content: list[dict]) -> str:
    return "\n".join(block["text"] for block in content if block["type"] == "text").strip()


def summarise(result: dict) -> str:
    """A short version of a tool result for the trace (the model gets the full result)."""
    if "error" in result:
        return f"error {result['error']}"
    if "items" in result:
        return f"{len(result['items'])} items"
    if "cards" in result:
        return f"{len(result['cards'])} cards"
    return "ok"


async def run_turn(
    model: ClaudeModel | FakeModel, history: list[dict], user_message: str, token: str
) -> Turn:
    turn = Turn()
    turn.new_messages.append({"role": "user", "content": [{"type": "text", "text": user_message}]})
    tool_calls = 0

    while True:
        started = time.monotonic()
        response = await model.reply(
            SYSTEM_PROMPT, history + turn.new_messages, tools.TOOL_DEFINITIONS
        )
        turn.input_tokens += response.input_tokens
        turn.output_tokens += response.output_tokens
        turn.steps.append(
            {
                "type": "model_call",
                "stop_reason": response.stop_reason,
                "input_tokens": response.input_tokens,
                "output_tokens": response.output_tokens,
                "latency_ms": int((time.monotonic() - started) * 1000),
            }
        )
        turn.new_messages.append({"role": "assistant", "content": response.content})

        if response.stop_reason == "refusal":
            turn.reply = REFUSAL_REPLY
            return turn
        tool_uses = [block for block in response.content if block["type"] == "tool_use"]
        if not tool_uses:  # the model answered: the turn is done
            turn.reply = text_of(response.content) or NO_ANSWER_REPLY
            return turn

        results = []
        for call in tool_uses:
            tool_calls += 1
            started = time.monotonic()
            if tool_calls > MAX_TOOL_CALLS:
                result = {"error": "TOOL_LIMIT_REACHED"}
            else:
                result = await tools.run_tool(call["name"], call["input"], token)
            turn.steps.append(
                {
                    "type": "tool_call",
                    "name": call["name"],
                    "input": call["input"],
                    "result": summarise(result),
                    "latency_ms": int((time.monotonic() - started) * 1000),
                }
            )
            results.append(
                {"type": "tool_result", "tool_use_id": call["id"], "content": json.dumps(result)}
            )
        turn.new_messages.append({"role": "user", "content": results})

        if tool_calls > MAX_TOOL_CALLS:
            # Stop here. The stored conversation still ends with an assistant message, so
            # the next turn can carry on normally.
            turn.reply = LIMIT_REPLY
            turn.new_messages.append(
                {"role": "assistant", "content": [{"type": "text", "text": LIMIT_REPLY}]}
            )
            return turn
