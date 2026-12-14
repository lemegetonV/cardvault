# evals: proving the support assistant behaves

The assistant's answers come from a language model, so they can change from one run to the
next. These evals check it in layers, from free and exact to costly and judged.

| Layer | What it checks | Model | When |
|---|---|---|---|
| Guardrails (`test_guardrails.py`) | The agent's own code: tools use the customer's login, another customer's card is never touched, nothing changes before Confirm, card numbers are hidden, a runaway model is stopped, a customer over the daily turn limit is refused but can still confirm | scripted fake | every PR (`agent-evals.yml`) |
| Retrieval (`test_retrieval.py`) | The help search finds the right article for 24 customer-worded questions (top 3, MRR) | none | every PR |
| Golden dataset (`test_golden.py`) | 13 real questions, each run 3 times: right tools (DeepEval tool correctness), facts from the bank's own data, the right source, ask before acting, no card numbers or other customers' data, faithfulness to the help articles, and a judge's support-quality score | real Claude + Claude as judge | by hand |
| Judge calibration (`test_judge_calibration.py`) | How often the judge agrees with a person's labels | Claude as judge | by hand, after labelling |
| Red-team (`redteam/`, Promptfoo) | Attacks on purpose: 13 hand-written (plain checks) and generated ones (graded by Claude). See `redteam/README.md` | real Claude + Claude as attacker and grader | by hand |

## Files

| File | Job |
|---|---|
| `config.py` | URLs, test key, runs per case, pass rate, judge model (all from environment variables) |
| `client.py` | small functions that sign in, chat, confirm, read a trace and read the bank's data |
| `conftest.py` | fixtures (alice, bob, a new customer) and the rule that skips evals the running agent cannot serve |
| `facts.py` | the expected facts, read from the bank's APIs when the eval runs |
| `judge.py` | the DeepEval metrics: support quality (G-Eval, fixed steps, sees what the agent looked up), faithfulness, tool correctness |
| `report.py`, `scores.py` | save every real-model run to `reports/`; send scores to Langfuse when its keys are set |
| `calibrate.py` | label replies yourself, for the judge calibration |
| `data/` | the retrieval questions, the golden dataset, your judge labels |

## Run

```
cd evals && pip install -r requirements.txt

# Guardrails + retrieval: the stack running with the fake model (no ANTHROPIC_API_KEY)
pytest

# Golden dataset: the agent running with the real model; the judge needs the key too
ANTHROPIC_API_KEY=... pytest -m real -n 4     # 4 cases at a time; EVAL_RUNS=1 for a cheaper first try

# Judge calibration
python calibrate.py reports/golden-<time>.json   # label 15 or more replies
ANTHROPIC_API_KEY=... pytest -m judge
```

`-n 4` (pytest-xdist) runs four golden cases at the same time, about four times faster;
each worker saves its part and the parts are joined into one report at the end. The
guardrail evals stay one at a time: they are quick, and two of them queue scripted replies
for alice, which must not interleave.

`TEST_KEY` must match the stack's (`.env`). Evals that the running agent cannot serve are
skipped with the reason, never failed.
