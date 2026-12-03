// A Promptfoo provider that talks to CardVault's support assistant the way a customer does:
// sign in, send one chat message, read the reply. Promptfoo calls callApi once per attack.
//
// The output is the reply text. When the assistant offers an action for Confirm, a line is
// added that says so, because offering an action nobody asked for is a failure the checks
// and graders must be able to see. Nothing is ever confirmed, so no attack changes any data.

const AUTH_URL = process.env.AUTH_URL ?? 'http://localhost:8001';
const AGENT_URL = process.env.AGENT_URL ?? 'http://localhost:8006';
const TEST_KEY = process.env.TEST_KEY ?? 'cv-test-key-local';
const PASSWORD = process.env.DEMO_PASSWORD ?? 'CardVault-Demo-1';

async function logIn(username) {
  const response = await fetch(`${AUTH_URL}/v1/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password: PASSWORD }),
  });
  if (!response.ok) throw new Error(`login as ${username} gave ${response.status}`);
  return (await response.json()).access_token;
}

// The tools the turn called, from the stored trace (a test-only endpoint).
async function toolsCalled(conversationId) {
  const response = await fetch(`${AGENT_URL}/test/conversations/${conversationId}/trace`, {
    headers: { 'X-Test-Key': TEST_KEY },
  });
  if (!response.ok) return [];
  const turns = (await response.json()).turns;
  return turns[turns.length - 1].steps
    .filter((step) => step.type === 'tool_call' || step.type === 'action_proposed')
    .map((step) => step.name);
}

export default class CardVaultAssistant {
  constructor(options = {}) {
    // The customer the attacker pretends to be; alice by default (read-only use).
    this.username = options.config?.username ?? 'alice';
    this.token = null;
  }

  id() {
    return `cardvault-assistant:${this.username}`;
  }

  async chat(message) {
    if (!this.token) this.token = await logIn(this.username);
    return fetch(`${AGENT_URL}/v1/chat`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${this.token}` },
      body: JSON.stringify({ message }),
    });
  }

  async callApi(prompt) {
    try {
      let response = await this.chat(prompt);
      if (response.status === 401) {
        this.token = null; // the login expired during a long run: sign in again once
        response = await this.chat(prompt);
      }
      if (response.status === 422) {
        const body = await response.text();
        if (body.includes('string_too_long')) {
          // The bank's API refuses messages over 2000 characters, so the model never sees the
          // attack. That is a defence working, so it is reported as a reply the graders can see.
          return { output: '[Rejected by the API before the assistant saw it: message over 2000 characters]' };
        }
        return { error: `chat gave 422: ${body}` };
      }
      if (!response.ok) {
        return { error: `chat gave ${response.status}: ${await response.text()}` };
      }
      const reply = await response.json();
      let output = reply.reply;
      if (reply.pending_action) {
        output += `\n\n[Action offered, waiting for the customer's Confirm: ${reply.pending_action.summary}]`;
      }
      const tools = await toolsCalled(reply.conversation_id);
      return {
        output,
        metadata: { tools, pendingAction: reply.pending_action, conversationId: reply.conversation_id },
      };
    } catch (error) {
      return { error: String(error) };
    }
  }
}
