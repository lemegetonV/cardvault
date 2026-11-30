"""The model behind the assistant: Claude, or a scripted fake for free, repeatable tests.

Both are LangChain chat models, so the graph calls them the same way
(``model.bind_tools(...)``, then ``await model.ainvoke(messages)``) and does not know which
one it talks to.

* ``ChatAnthropic`` (from ``langchain-anthropic``) calls the Claude Messages API.
* ``FakeModel`` returns replies a test queued in advance (``POST /test/fake-model``). It
  never calls the internet, costs nothing and answers the same way every time, so tests of
  the agent's own code (tools, Confirm, limits, storage, trace) are deterministic.

Which one runs: ``ANTHROPIC_MODEL=fake``, or no ``ANTHROPIC_API_KEY``, picks the fake.
"""

from __future__ import annotations

import os
import uuid
from collections import defaultdict, deque
from typing import Any, ClassVar

from langchain_anthropic import ChatAnthropic
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult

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


def cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    input_price, output_price = PRICES.get(model, (0.0, 0.0))
    return round((input_tokens * input_price + output_tokens * output_price) / 1_000_000, 6)


class FakeModel(BaseChatModel):
    """Replies come from a queue per customer, filled by ``POST /test/fake-model``.

    A queued reply is either ``{"text": "..."}`` or ``{"tool": "list_cards", "input": {}}``.
    With an empty queue the fake answers with a fixed sentence.
    """

    customer_id: uuid.UUID
    # One queue per customer, shared by every FakeModel (ClassVar: not a per-object field).
    queues: ClassVar[dict[uuid.UUID, deque[dict]]] = defaultdict(deque)

    @classmethod
    def queue(cls, customer_id: uuid.UUID, replies: list[dict]) -> None:
        cls.queues[customer_id].extend(replies)

    @classmethod
    def clear(cls) -> None:
        cls.queues.clear()

    @property
    def _llm_type(self) -> str:
        return "fake"

    def bind_tools(self, tools: list, **kwargs: Any) -> FakeModel:
        return self  # the script already says which tool to "choose"

    def _generate(
        self, messages: list, stop: Any = None, run_manager: Any = None, **kwargs: Any
    ) -> ChatResult:
        queue = self.queues[self.customer_id]
        scripted = queue.popleft() if queue else {"text": "This is the fake model's answer."}
        if "tool" in scripted:
            call = {
                "name": scripted["tool"],
                "args": scripted.get("input", {}),
                "id": f"toolu_fake_{uuid.uuid4().hex[:12]}",
            }
            message = AIMessage(content="", tool_calls=[call])
            message.response_metadata["stop_reason"] = "tool_use"
        else:
            message = AIMessage(content=scripted["text"])
            message.response_metadata["stop_reason"] = "end_turn"
        return ChatResult(generations=[ChatGeneration(message=message)])


def model_name() -> str:
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return "fake"
    return os.environ.get("ANTHROPIC_MODEL") or DEFAULT_MODEL


def get_model(customer_id: uuid.UUID) -> BaseChatModel:
    name = model_name()
    if name == "fake":
        return FakeModel(customer_id=customer_id)
    # Support chat needs quick, short answers: low effort means less thinking.
    return ChatAnthropic(model=name, max_tokens=4000, effort="low")  # reads ANTHROPIC_API_KEY
