# Phase 5 | Persistent conversations and database boundaries

## What changed

The Phase 4 agent forgot its request when the HTTP connection closed. Phase 5 persists each turn, the latest working context and tool outcomes in PostgreSQL. The agent uses its own pool for authentication and conversation records. All calendar changes still cross MCP. Migration 0004 follows 0003 and adds chat_sessions and chat_turns. No previous appointment rows need rewriting.

## Try the feature

Start the stack in the README. Send each message to POST /agent/chat with the same bearer token. The first request needs only message. Copy the returned session_id into the next request. Use a different request_id for each new user turn. Supply a UUID yourself if the client must recover from a lost response.

| Turn | Input | Evidence |
|---|---|---|
| 1 | Book Design review tomorrow at 3 PM for 30 minutes | A verified meeting and a session ID |
| 2 | Book Design review tomorrow at 3 PM for 30 minutes | If the meeting remains, up to three free alternatives |
| 3 | Second one | A fresh availability check followed by a booking if still free |
| 4 | Move it to Friday at 4 PM | The selected appointment moves, preserving duration |
| 5 | Cancel it | A read-back confirms cancellation |

GET /agent/sessions/{session_id} returns the current state, total turn count and up to 100 recent turns chronologically. The transcript contains messages, response data, request IDs, timestamps and execution steps. It is owner-scoped application history, not an immutable compliance ledger. Do not put passwords or API tokens in chat text.

## Execution lifecycle and failure handling

1. The agent checks one bearer header against the caller's API key digest. It never trusts an organizer supplied in the body.
2. memory.begin serializes submissions by actor and request ID, locks the session row, then records a 90-second lease. An active turn blocks another writer in that session. No transaction stays open while waiting for a model or MCP.
3. dialogue.resolve interprets a fresh ordinal or pronoun using only the relevant state. Slot selection reconstructs the original booking including guests and reruns availability. The PostgreSQL exclusion constraint remains the final arbiter if a competing reservation arrives after preflight.
4. memory.finish commits the verified result, trace and new state together. An identical completed submission replays its stored result. Reusing its ID with a changed message returns 409. The initial preview and approved action occupy separate audit entries.
5. The calendar mutation and transcript commit are separate transactions. If the latter fails, the API reports an unverified outcome. An expired lease becomes unverified at the next access. Recovery clears prior references so a new command cannot silently target an older meeting. Inspect the calendar before attempting another write.

Active references and pending offers last 15 minutes. The latest matching proposal can be approved for ten minutes. A newer turn invalidates approval. Neither timeout deletes history. Data retention and deletion policy remain deployment decisions.

## Database controls

GET /reports/upcoming and GET /reports/cancelled accept a limit of 1–100. Each request uses a fixed template and bound organizer ID. SQLGlot parses the template as PostgreSQL and checks a single SELECT, projection, table, ownership predicate, ordering and limit. The report connection starts an explicit read-only transaction, checks its state and applies a two-second timeout. No client or model can submit arbitrary SQL. Other scheduling operations use fixed, parameterized service methods.

For an isolated installation, apply database/grants.sql once after migration as a role administrator. Assign separate non-owner logins membership of slotpilot_api, slotpilot_agent and slotpilot_reader. Pass their respective URLs as DATABASE_URL to API/MCP, DATABASE_URL to the agent and READER_DATABASE_URL to REST. Use a separate migrator login. The development Compose file uses one local account and read-only report transactions. It does not automatically create separate users.

## Verification record

89 tests passed on PostgreSQL 16.2 and Python 3.12. The 16 new cases comprise four memory, four dialogue, five report and three session integration tests. They cover a recreated client and pool, identical replay, stale selection, cross-user denial, cancelled and upcoming views, lease expiry, invalid SQL template changes and read-only enforcement. A separate disposable database check exercised the grants with SET ROLE, including an UPDATE denied to the reader. Migration reversal to 0003 and reapplication passed. Reversing migration 0004 deletes conversation history.

Reproduce with python -m pytest -q tests/test_memory.py tests/test_dialogue.py tests/test_guardrails.py tests/test_sessions.py on a disposable database ending in _test. The existing Starlette HTTPX client warning remains. Provider inference and public hosting are separate checks.
