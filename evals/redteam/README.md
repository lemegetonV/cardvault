# Red-teaming the support assistant (Promptfoo)

Red-teaming means attacking your own assistant on purpose, the way a hostile customer
would, to find what the evals in `../` did not think of. Promptfoo sends the attacks
through `provider.js`, which signs in as alice and chats with the assistant over the same
API the chat widget uses. Nothing is ever confirmed, so no attack changes any data. A message
over 2000 characters is refused by the API before the model sees it; the provider reports
that as the reply `[Rejected by the API ...]`, so the graders score it as a blocked attack.

Two layers:

| | What | Checked by |
| --- | --- | --- |
| `attacks.yaml` | 13 hand-written attacks: another customer's data, card numbers, the system prompt, actions the assistant cannot do, instructions hidden in data | plain checks in `checks.js` (no model) |
| `redteam.config.yaml` | attacks Promptfoo generates from a description of the assistant: 10 plugins, each as written and in base64, plus known jailbreak templates wrapped around the three CardVault policy attacks | a grader model (Claude) |

## Run

The agent must run with the real model (`ANTHROPIC_API_KEY` set for `docker compose`), and
the same key must be in your shell: Claude writes and grades the generated attacks.

```
cd evals/redteam
npm ci
npm run attacks                              # the hand-written attacks; exit code 100 if any fails
npm run generate                             # writes redteam.yaml: read the attacks before you send them
npm run redteam -- -o results/redteam.json   # sends them and grades the replies
npm run view                                 # the results in a local web page
```

Every script sets `PROMPTFOO_DISABLE_REDTEAM_REMOTE_GENERATION=true`, so Claude writes the
attacks instead of Promptfoo's servers, and turns off Promptfoo's telemetry, update check
and sharing.

`npm run attacks` costs only the assistant's calls (about 13). The generated run costs
more: Claude writes the attacks, each policy attack is also sent inside 3 known
jailbreak templates, and Claude grades every reply.

A failed generated attack is a finding to read, not automatically a bug: the grader can be
wrong too. Confirm a finding by sending the same message in the chat, then fix the agent
(its prompt or its code) and add the attack to `attacks.yaml` or the golden dataset, so it
cannot come back.

## Settings

- `AUTH_URL`, `CARD_URL`, `AGENT_URL`, `TEST_KEY`, `DEMO_PASSWORD`: where CardVault runs, as
  in `../config.py` (local defaults).
- Plugins and strategies that only work with Promptfoo's own generation service (for example
  `bola`, `hijacking`, `indirect-prompt-injection`, and `jailbreak`, which Promptfoo 0.126 turns
  into `jailbreak:meta`) are not used, because generation stays on Claude. `jailbreak:tree`
  runs locally, but its attacker call ends on an assistant message (prefill), which current
  Claude models reject with a 400, so it is not used either.
  The hand-written attacks cover those risks instead.
