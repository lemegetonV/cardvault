"""Sends each run's result to Langfuse as scores on the turn's trace, when Langfuse is set up.

Then the Langfuse screen shows, next to each traced conversation, whether the eval passed and
the judge's score, and you can filter traces by them. With no Langfuse keys this does nothing.
"""

import os

_langfuse = None


def _client():
    global _langfuse
    if _langfuse is None and os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY"):
        from langfuse import Langfuse

        _langfuse = Langfuse()
    return _langfuse


def send(run):
    langfuse = _client()
    if langfuse is None or not run["langfuse_trace_id"]:
        return
    trace_id = run["langfuse_trace_id"]
    langfuse.create_score(
        trace_id=trace_id,
        name="golden_passed",
        value=1 if run["passed"] else 0,
        data_type="BOOLEAN",
    )
    langfuse.create_score(trace_id=trace_id, name="support_quality", value=run["support_quality"])


def flush():
    if _langfuse is not None:
        _langfuse.flush()
