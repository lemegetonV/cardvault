"""The model behind the assistant: Claude, or a scripted fake for free, repeatable tests.

Both have the same method, ``reply(system, messages, tools)``, and return a ``ModelReply``,
so the agent loop does not know (or care) which one it talks to.

* ``ClaudeModel`` calls the Claude Messages API with the Anthropic Python SDK.
* ``FakeModel`` returns replies a test queued in advance (``POST /test/fake-model``). It
  never calls the internet, costs nothing and answers the same way every time, so tests of
  the agent's own code (tools, limits, storage, trace) are deterministic.

Which one runs: ``ANTHROPIC_MODEL=fake``, or no ``ANTHROPIC_API_KEY``, picks the fake.
"""

from __future__ import annotations

import os
import uuid
from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Any

import anthropic

# The cheapest current model by default; set ANTHROPIC_MODEL to compare Sonnet or Opus.
DEFAULT_MODEL = "claude-haiku-5-5"

# US dollars per million tokens (input, output), for the cost shown in each trace.
# (Haiku's price is for prompts up to 100K tokens; support chats stay far below that.)
PRICES = {
    "claude-opus-5-5": (4.00, 20.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
    "fake": (0.0, 0.0),
}


@dataclass
class ModelReply:
    content: list[dict[str, Any]]  # content blocks as plain dictionaries
    stop_reason: str  # "end_turn", "tool_use", "max_tokens" or "refusal"
    input_tokens: int
    output_tokens: int
    model: str


def cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    input_price, output_price = PRICES.get(model, (0.0, 0.0))
    return round((input_tokens * input_price + output_tokens * output_price) / 1_000_000, 6)


class ClaudeModel:
    def __init__(self, model: str) -> None:
        self.model = model
        self.client = anthropic.AsyncAnthropic()  # reads ANTHROPIC_API_KEY

    async def reply(self, system: str, messages: list[dict], tools: list[dict]) -> ModelReply:
        response = await self.client.messages.create(
            model=self.model,
            max_tokens=4000,
            system=system,
            messages=messages,
            tools=tools,
            # Support chat needs quick, short answers: low effort means less thinking.
            output_config={"effort": "low"},
        )
        return ModelReply(
            # Keep every block (thinking blocks too): the API needs them back unchanged
            # on the next request of the same conversation.
            content=[b.model_dump(mode="json", exclude_none=True) for b in response.content],
            stop_reason=response.stop_reason or "end_turn",
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
            model=self.model,
        )


class FakeModel:
    """Replies come from a queue per customer, filled by ``POST /test/fake-model``.

    A queued reply is either ``{"text": "..."}`` or ``{"tool": "list_cards", "input": {}}``.
    With an empty queue the fake answers with a fixed sentence.
    """

    model = "fake"
    queues: dict[uuid.UUID, deque[dict]] = defaultdict(deque)

    @classmethod
    def queue(cls, customer_id: uuid.UUID, replies: list[dict]) -> None:
        cls.queues[customer_id].extend(replies)

    @classmethod
    def clear(cls) -> None:
        cls.queues.clear()

    def __init__(self, customer_id: uuid.UUID) -> None:
        self.customer_id = customer_id

    async def reply(self, system: str, messages: list[dict], tools: list[dict]) -> ModelReply:
        queue = self.queues[self.customer_id]
        scripted = queue.popleft() if queue else {"text": "This is the fake model's answer."}
        if "tool" in scripted:
            block = {
                "type": "tool_use",
                "id": f"toolu_fake_{uuid.uuid4().hex[:12]}",
                "name": scripted["tool"],
                "input": scripted.get("input", {}),
            }
            return ModelReply([block], "tool_use", 0, 0, self.model)
        block = {"type": "text", "text": scripted["text"]}
        return ModelReply([block], "end_turn", 0, 0, self.model)


def model_name() -> str:
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return "fake"
    return os.environ.get("ANTHROPIC_MODEL") or DEFAULT_MODEL


def get_model(customer_id: uuid.UUID) -> ClaudeModel | FakeModel:
    name = model_name()
    if name == "fake":
        return FakeModel(customer_id)
    return ClaudeModel(name)
