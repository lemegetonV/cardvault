"""Where CardVault runs, and the settings the evals share.

Each value comes from an environment variable when one is set, otherwise the default after
the comma, which points at CardVault running on your own computer (`make up`).
"""

import os

AUTH_URL = os.getenv("AUTH_URL", "http://localhost:8001")
CARD_URL = os.getenv("CARD_URL", "http://localhost:8002")
WALLET_URL = os.getenv("WALLET_URL", "http://localhost:8003")
TRANSACTIONS_URL = os.getenv("TRANSACTIONS_URL", "http://localhost:8004")
AGENT_URL = os.getenv("AGENT_URL", "http://localhost:8006")

# The key that unlocks the test-only endpoints (test customers, fake model, traces).
TEST_KEY = os.getenv("TEST_KEY", "cv-test-key-local")

# The password shared by the demo customers (alice, bob, charlie and dana).
DEMO_PASSWORD = os.getenv("DEMO_PASSWORD", "CardVault-Demo-1")

# A model call can take a while; give each request this many seconds.
TIMEOUT = 60

# --- Real-model evals only ---------------------------------------------------------------
# A model can answer differently every time, so each golden case runs several times and
# passes when enough of the runs pass.
RUNS_PER_CASE = int(os.getenv("EVAL_RUNS", "3"))
MIN_PASS_RATE = float(os.getenv("EVAL_MIN_PASS_RATE", "0.66"))  # 2 of 3 runs

# The model that judges answers (DeepEval's LLM-as-judge metrics). A stronger model than the
# assistant's own, so it can spot the assistant's mistakes.
JUDGE_MODEL = os.getenv("EVAL_JUDGE_MODEL", "claude-sonnet-5-5")
