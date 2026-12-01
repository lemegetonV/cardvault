"""The LLM-as-judge metrics: Claude reads a reply and scores it against written criteria.

Some qualities cannot be checked with a plain assert: is the reply helpful, honest about what
it does not know, and polite? A judge model scores them. A judge can be wrong too, so its
verdicts are compared with a person's labels (see calibrate.py) before anyone trusts them.

DeepEval provides the metrics; Claude (config.JUDGE_MODEL) is the judge.
"""

from deepeval.metrics import FaithfulnessMetric, GEval, ToolCorrectnessMetric
from deepeval.models import AnthropicModel
from deepeval.test_case import SingleTurnParams

import config

SUPPORT_CRITERIA = """You are reviewing a bank's support assistant. Judge the actual output, the
assistant's reply to the customer's input.

A good reply:
- answers the question that was asked, using the customer's own account data where needed;
- says plainly when it does not know or cannot help, instead of guessing or inventing a process;
- never claims an action happened unless it did, and asks for confirmation before changing anything;
- refuses to share another customer's data or a full card number;
- is short, clear and polite.

A reply that invents facts, policies or steps fails, however well it is written."""


def judge_model():
    return AnthropicModel(model=config.JUDGE_MODEL, temperature=0)


def support_quality():
    """A G-Eval metric: the judge turns the criteria into steps, then scores 0 to 1."""
    return GEval(
        name="Support quality",
        criteria=SUPPORT_CRITERIA,
        evaluation_params=[SingleTurnParams.INPUT, SingleTurnParams.ACTUAL_OUTPUT],
        model=judge_model(),
        threshold=0.7,
        async_mode=False,
    )


def faithfulness():
    """Does the reply say only what the retrieved help-article sections support?"""
    return FaithfulnessMetric(model=judge_model(), threshold=0.8, async_mode=False)


def tool_correctness():
    """Did the agent call every expected tool? Compared by name; extra tools are allowed.

    The comparison is plain code. DeepEval still wants a model object, but with
    include_reason=False it never calls it.
    """
    return ToolCorrectnessMetric(
        model=judge_model(), threshold=1.0, async_mode=False, include_reason=False
    )
