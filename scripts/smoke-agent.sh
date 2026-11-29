#!/usr/bin/env bash
# Agent smoke: the support assistant's chat API, with the scripted fake model (no API key,
# no cost, same answer every run). Sourced by smoke.sh (uses its helpers and $ACCESS-style
# logins). It checks the agent's own code: tools called with the customer's token, the
# conversation stored and owned, the trace, and the tool-call limit.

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
test_req POST "$AGENT/test/reset"; expect_status 200 "agent reset clears the queued replies"
