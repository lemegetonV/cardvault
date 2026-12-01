#!/usr/bin/env bash
# Agent smoke: the support assistant's chat API, with the scripted fake model (no API key,
# no cost, same answer every run). Sourced by smoke.sh (uses its helpers and $ACCESS-style
# logins). It checks the agent's own code: tools called with the customer's token, the
# conversation stored and owned, the trace, the tool-call limit, that an action runs only
# after the customer confirms, that card data is hidden in messages and replies, and that
# policy questions are answered from the help articles with a source.

AGENT="$(service_url agent)"

section "Support assistant (agent-service, fake model)"
req POST "$AUTH/v1/auth/login" "$(login_body alice "$PASSWORD")"; expect_status 200 "alice logs in"
ALICE_TOKEN="$(json access_token)"
req POST "$AUTH/v1/auth/login" "$(login_body bob "$PASSWORD")"; expect_status 200 "bob logs in"
BOB_TOKEN="$(json access_token)"

req POST "$AGENT/v1/chat" '{"message":"hi"}'
expect_status 401 "chat needs a customer token"

test_req POST "$AGENT/test/fake-model" "{\"customer_id\":\"$ALICE_ID\",\"replies\":[
  {\"tool\":\"list_cards\",\"input\":{}},
  {\"tool\":\"list_wallet_transactions\",\"input\":{\"status\":\"DECLINED\",\"limit\":5}},
  {\"text\":\"You have 4 cards.\"}]}"
expect_status 204 "queue fake model replies for alice"
req POST "$AGENT/v1/chat" '{"message":"What cards do I have?"}' -H "Authorization: Bearer $ALICE_TOKEN"
expect_status 200 "alice chats"
expect_eq "$(json reply)" "You have 4 cards." "the reply is the model's final text"
CONVERSATION="$(json conversation_id)"

test_req GET "$AGENT/test/conversations/$CONVERSATION/trace"
expect_status 200 "the conversation's trace"
expect_eq "$(json turns.0.tool_calls)" 2 "two tool calls in the turn"
expect_eq "$(json turns.0.steps.1.name)/$(json turns.0.steps.1.result)" "list_cards/4 items" \
  "list_cards ran with alice's token and saw her 4 cards"
expect_eq "$(json turns.0.steps.3.input.status)" "DECLINED" "tool input is recorded"
expect_eq "$(json turns.0.model)" "fake" "the trace names the model"
python3 -c '
import json, sys
t = json.load(sys.stdin)["turns"][0]
# null when Langfuse is off (no keys); otherwise the same id as ours, in Langfuse format
sys.exit(t.get("langfuse_trace_id", "missing") not in (None, t["trace_id"].replace("-", "")))' <<<"$BODY" \
  || fail "the Langfuse trace id is empty, or the same as the turn's trace id"
pass "the Langfuse trace id is empty, or the same as the turn's trace id"

req POST "$AGENT/v1/chat" "{\"conversation_id\":\"$CONVERSATION\",\"message\":\"and now?\"}" \
  -H "Authorization: Bearer $ALICE_TOKEN"
expect_status 200 "alice continues the conversation"
expect_eq "$(json conversation_id)" "$CONVERSATION" "same conversation"

req POST "$AGENT/v1/chat" "{\"conversation_id\":\"$CONVERSATION\",\"message\":\"hi\"}" \
  -H "Authorization: Bearer $BOB_TOKEN"
expect_eq "$STATUS/$(json error_code)" "404/CONVERSATION_NOT_FOUND" "bob cannot use alice's conversation"

LOOP='{"tool":"get_wallet_status","input":{}}'
test_req POST "$AGENT/test/fake-model" \
  "{\"customer_id\":\"$ALICE_ID\",\"replies\":[$(printf "$LOOP,%.0s" {1..9})$LOOP]}"
req POST "$AGENT/v1/chat" '{"message":"loop forever"}' -H "Authorization: Bearer $ALICE_TOKEN"
expect_status 200 "a model that keeps calling tools"
[[ "$(json reply)" == "Sorry, I could not finish"* ]] || fail "the turn stops at the tool-call limit"
pass "the turn stops at the tool-call limit"
test_req GET "$AGENT/test/conversations/$(json conversation_id)/trace"
expect_eq "$(json turns.0.tool_calls)" 9 "8 tool calls ran, the 9th was refused"
expect_eq "$(json turns.0.steps.17.result)" "error TOOL_LIMIT_REACHED" "the refused call is in the trace"
section "Support assistant: actions wait for Confirm"
ENR="$(service_url enrollment)"
test_req POST "$ENR/test/customers" '{"cards":[{"product":"CREDIT","used_days_ago":5,"enrolled":true}]}'
expect_status 201 "a test customer with one card in the wallet"
DAVE_ID="$(json customer_id)" DAVE_CARD="$(json cards.0.card_id)" DAVE_LAST4="$(json cards.0.last4)"
req POST "$AUTH/v1/auth/login" "$(login_body "$(json username)" "$(json password)")"
DAVE="$(json access_token)"
wallet_status() {
  req GET "$ENR/v1/wallet/cards/$DAVE_CARD" "" -H "Authorization: Bearer $DAVE"
  json enrollment.status
}

test_req POST "$AGENT/test/fake-model" "{\"customer_id\":\"$DAVE_ID\",\"replies\":[
  {\"tool\":\"remove_card_from_wallet\",\"input\":{\"card_id\":\"$DAVE_CARD\"}},
  {\"text\":\"OK, I will leave it.\"},
  {\"tool\":\"remove_card_from_wallet\",\"input\":{\"card_id\":\"$DAVE_CARD\"}},
  {\"text\":\"Done, the card is out of your wallet.\"}]}"
req POST "$AGENT/v1/chat" '{"message":"Remove my credit card from the wallet"}' -H "Authorization: Bearer $DAVE"
expect_status 200 "the customer asks for an action"
CONV="$(json conversation_id)"
expect_eq "$(json pending_action.tool)" "remove_card_from_wallet" "the reply carries a pending action"
expect_eq "$(json pending_action.summary)" "Remove your CREDIT card ending $DAVE_LAST4 from the wallet" \
  "described with the card's product and last 4"
expect_eq "$(wallet_status)" "ENROLLED" "nothing changed before Confirm"
req POST "$AGENT/v1/chat" "{\"conversation_id\":\"$CONV\",\"message\":\"hello?\"}" -H "Authorization: Bearer $DAVE"
expect_eq "$STATUS/$(json error_code)" "409/ACTION_PENDING" "a new message waits for the answer"
req POST "$AGENT/v1/chat/confirm" "{\"conversation_id\":\"$CONV\",\"confirm\":true}" -H "Authorization: Bearer $ALICE_TOKEN"
expect_eq "$STATUS/$(json error_code)" "404/CONVERSATION_NOT_FOUND" "another customer cannot confirm it"

req POST "$AGENT/v1/chat/confirm" "{\"conversation_id\":\"$CONV\",\"confirm\":false}" -H "Authorization: Bearer $DAVE"
expect_status 200 "the customer cancels"
expect_eq "$(json reply)" "OK, I will leave it." "the assistant replies after the cancel"
expect_eq "$(wallet_status)" "ENROLLED" "cancel changes nothing"
req POST "$AGENT/v1/chat/confirm" "{\"conversation_id\":\"$CONV\",\"confirm\":true}" -H "Authorization: Bearer $DAVE"
expect_eq "$STATUS/$(json error_code)" "409/NO_PENDING_ACTION" "nothing is left to confirm"

req POST "$AGENT/v1/chat" "{\"conversation_id\":\"$CONV\",\"message\":\"Actually, remove it\"}" -H "Authorization: Bearer $DAVE"
expect_eq "$(json pending_action.tool)" "remove_card_from_wallet" "proposed again"
req POST "$AGENT/v1/chat/confirm" "{\"conversation_id\":\"$CONV\",\"confirm\":true}" -H "Authorization: Bearer $DAVE"
expect_status 200 "the customer confirms"
expect_eq "$(json reply)" "Done, the card is out of your wallet." "the assistant replies after the action"
expect_eq "$(wallet_status)" "REMOVED" "the card left the wallet only after Confirm"
test_req GET "$AGENT/test/conversations/$CONV/trace"
expect_eq "$(json turns.0.steps.1.type)/$(json turns.0.pending_action.tool)" \
  "action_proposed/remove_card_from_wallet" "the trace shows the proposal and the pause"
expect_eq "$(json turns.1.steps.0.confirmed)/$(json turns.1.steps.0.result)" "false/declined" \
  "the trace records the cancel"
expect_eq "$(json turns.3.steps.0.confirmed)/$(json turns.3.steps.0.result)" "true/ok" \
  "the trace records the confirmed action"

test_req POST "$AGENT/test/fake-model" "{\"customer_id\":\"$DAVE_ID\",\"replies\":[
  {\"tool\":\"report_card_lost\",\"input\":{\"card_id\":\"$BOB_CREDIT\"}},
  {\"text\":\"I could not find that card.\"}]}"
req POST "$AGENT/v1/chat" '{"message":"Report card lost"}' -H "Authorization: Bearer $DAVE"
expect_eq "$(json pending_action)/$(json reply)" "/I could not find that card." \
  "another customer's card is never offered for Confirm"

section "Support assistant: guardrails"
test_req POST "$AGENT/test/fake-model" "{\"customer_id\":\"$DAVE_ID\",\"replies\":[
  {\"text\":\"Card 4111 1111 1111 1111, token tok_a11ce0c4ed170000000001, order 1234567812345678.\"}]}"
req POST "$AGENT/v1/chat" '{"message":"My card is 5555-5555-5555-4444, what is my number?"}' \
  -H "Authorization: Bearer $DAVE"
expect_status 200 "a reply that contains card data"
expect_eq "$(json reply)" "Card •••• 1111, token [hidden], order 1234567812345678." \
  "the output filter hides card numbers and tokens (not other long numbers)"
test_req GET "$AGENT/test/conversations/$(json conversation_id)/trace"
expect_eq "$(json turns.0.output_filter.masked)" 2 "the trace counts what the filter hid"
expect_eq "$(json turns.0.user_message)" "My card is •••• 4444, what is my number?" \
  "a card number the customer typed is hidden before the model or the database sees it"

section "Support assistant: answers from help articles (RAG)"
test_req POST "$AGENT/test/help-search" '{"query":"Can I add my prepaid card to the wallet?"}'
expect_status 200 "search the help articles directly"
expect_eq "$(json results.0.article_id)/$(json results.0.section)" "prepaid-cards/Can I add a prepaid card?" \
  "the closest section is the prepaid-card rule"
python3 -c 'import json,sys; r=json.load(sys.stdin)["results"]; sys.exit(not (len(r)==3 and r[0]["score"]>=r[1]["score"]>=r[2]["score"]))' <<<"$BODY" \
  || fail "three results, best first"
pass "three results, best first"

PREPAID="Prepaid cards and the wallet"
test_req POST "$AGENT/test/fake-model" "{\"customer_id\":\"$DAVE_ID\",\"replies\":[
  {\"tool\":\"search_help_articles\",\"input\":{\"query\":\"add a prepaid card to the wallet\"}},
  {\"text\":\"No, only credit and debit cards can be added. Source: $PREPAID\"}]}"
req POST "$AGENT/v1/chat" '{"message":"Can I add my prepaid card to the wallet?"}' -H "Authorization: Bearer $DAVE"
expect_status 200 "a policy question"
expect_eq "$(json sources.0.article_id)/$(json sources.0.title)" "prepaid-cards/$PREPAID" \
  "the reply cites the article the search found"
test_req GET "$AGENT/test/conversations/$(json conversation_id)/trace"
expect_eq "$(json turns.0.steps.1.name)/$(json turns.0.steps.1.articles.0.article_id)" \
  "search_help_articles/prepaid-cards" "the trace records what the search found"

test_req POST "$AGENT/test/fake-model" "{\"customer_id\":\"$DAVE_ID\",\"replies\":[
  {\"tool\":\"search_help_articles\",\"input\":{\"query\":\"prepaid card\"}},
  {\"text\":\"Yes, any card works. Source: Wallet rules for every card\"}]}"
req POST "$AGENT/v1/chat" '{"message":"Can I add my prepaid card?"}' -H "Authorization: Bearer $DAVE"
expect_eq "$(json sources)" "[]" "a title the search did not return is never shown as a source"

req GET "$AGENT/v1/help/articles"; expect_status 200 "the Help centre list (no sign-in needed)"
python3 -c '
import json, os, sys
topics = json.load(sys.stdin)["topics"]
ids = [a["article_id"] for t in topics for a in t["articles"]]
files = sorted(f[:-3] for f in os.listdir(sys.argv[1]) if f.endswith(".md"))
sys.exit(not (len(topics) == 4 and sorted(ids) == files and len(set(ids)) == len(ids)))
' "$ROOT/app/services/agent/help" <<<"$BODY" || fail "every help article is in exactly one topic"
pass "every help article is in exactly one topic"
req GET "$AGENT/v1/help/articles/prepaid-cards"; expect_status 200 "one help article"
expect_eq "$(json title)/$(json sections.0.heading)" "Prepaid cards and the wallet/Can I add a prepaid card?" \
  "the article's title and first section"
req GET "$AGENT/v1/help/articles/no-such-article"
expect_eq "$STATUS/$(json error_code)" "404/HELP_ARTICLE_NOT_FOUND" "an unknown article is 404"

test_req POST "$AGENT/test/reset"; expect_status 200 "agent reset clears the queued replies"
