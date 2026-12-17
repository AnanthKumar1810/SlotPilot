# Phase 4 | Scheduling agent

The separate agent service accepts one instruction at POST /agent/chat on port 8002. It has no database credentials. It forwards the caller's bearer token to the configured MCP server and selects from the intersection of discovered tools and nine known operations. Set SLOTPILOT_MCP_URL only to a trusted service. The default is http://127.0.0.1:8001/mcp.

## Run a complete example

Follow the [README](../README.md) to start PostgreSQL, REST, MCP and the agent. From a host environment with the project dependencies, API_TOKEN and a free demo calendar, run `python -m slotpilot.agent_demo`. The default local planner requires no provider. It uses Asia/Kolkata time. The script leaves one cancelled appointment in the demo history.

For an individual request in PowerShell, run the following with API_TOKEN already set.

```powershell
$headers = @{ Authorization = "Bearer $env:API_TOKEN" }
$body = @{ message = "Book Design review tomorrow at 3 PM for 30 minutes"; request_id = [guid]::NewGuid().ToString() }
$uri = "http://127.0.0.1:8002/agent/chat"
$reply = Invoke-RestMethod -Method Post -Uri $uri -Headers $headers -ContentType "application/json" -Body ($body | ConvertTo-Json -Depth 10)
$reply | ConvertTo-Json -Depth 10
```

The local planner recognizes explicit commands. Substitute real UUIDs for the placeholders.

| Message | Behavior |
|---|---|
| Book Design review tomorrow at 3 PM for 30 minutes | Checks all participants, books if free, reads back |
| Book Review with GUEST_UUID tomorrow at 3 PM for 30 minutes | Adds the guest to the preflight and booking |
| List my meetings | Returns active meetings |
| Get MEETING_UUID | Returns the current state |
| Reschedule MEETING_UUID tomorrow at 4 PM for 30 minutes | Moves all reservations together |
| Add GUEST_UUID to MEETING_UUID | Invites a participant |
| Remove GUEST_UUID from MEETING_UUID | Releases the guest's slot |
| Cancel MEETING_UUID | Cancels and checks the stored state |
| Check availability tomorrow at 3 PM for 30 minutes | Checks the specified interval |
| Suggest slots tomorrow at 3 PM for 30 minutes | Finds up to three slots within the next 24 hours |

Dates can be today, tomorrow or YYYY-MM-DD. An occupied booking request returns suggestions without selecting a substitute. Names alone do not resolve guest identities. Each request is independent. “Move it” needs an explicit meeting ID in local mode.

## Optional language model

Configure AGENT_MODEL and AGENT_MODEL_URL together. The URL must be the full OpenAI-compatible chat completions endpoint. For example, with a tool-capable model already installed in Ollama on the host, use http://127.0.0.1:11434/v1/chat/completions for a host process, or http://host.docker.internal:11434/v1/chat/completions for Docker Desktop. Set AGENT_MODEL to the installed model name. For a hosted provider use HTTPS and set AGENT_MODEL_KEY if required. Restart the agent. Leave all three variables unset or empty for local mode.

An enabled provider receives the user's message, tool schemas and relevant calendar observations, including appointment titles and IDs. Use only approved providers and demo data. The MCP bearer and database credentials stay out of model prompts. Model responses select a tool or request clarification. The runtime synthesizes the final message from tool data.

A model-selected write returns status confirm and a proposal. Review the exact tool, IDs and times first. Only if they are correct, send the same request with the proposal as approval.

```powershell
$body.approval = $reply.proposal
$body.request_id = $reply.request_id
Invoke-RestMethod -Method Post -Uri $uri -Headers $headers -ContentType "application/json" -Body ($body | ConvertTo-Json -Depth 10)
```

The model replans on submission. If the tool or arguments change, the agent requests review again. Local grammar commands execute explicit writes immediately. The approval step does not replace organizer authentication or participant consent.

## Engineering walkthrough

1. **agent.py** authenticates through MCP initialization before planning. Each request has an isolated client and a 45-second timeout.
2. **planner.py and local_plan.py** select one action per step. Configuration errors fail closed. The provider sees no tool-level idempotency keys.
3. **runtime.py** checks schemas, participant IDs and target IDs. It stops on repeated decisions and after five planning steps. At most one logical write is allowed. A tool gets at most two attempts on timeout or a 503, each with a six-second timeout.
4. **Verification** fetches the stored appointment through get_appointment. A mismatch or uncertain write produces unverified. Inspect the calendar before retrying. The trace contains tool names, attempts and outcomes, without hidden reasoning.
5. **Replay boundary** the same request_id produces the same actor-scoped mutation key. A lost MCP reply can be retried without a second booking. There is no durable chat response cache. Repeating an entire booking request can encounter its own previous reservation and display alternatives. Use a new request ID for a different operation.

HTTP 401 indicates invalid authentication. A 503 can indicate a configuration or transport failure. For successful HTTP responses inspect status. Only completed reports a finished operation or a returned read. Other states include clarify, confirm, stopped, conflict, failed and unverified.

## Verification and remaining work

73 tests passed on Python 3.12 and PostgreSQL 16.2, including 47 previous cases, 9 local grammar cases, 6 simulated provider cases and 11 agent cases. The agent tests include a dropped reply after commit, stale verification data, unauthorized access, rejected invented targets, incomplete configuration, model confirmation and budget exhaustion. Ruff and pip check passed. One existing Starlette test-client deprecation warning remains.

In the independent three-process test, the local agent discovered all nine tools, booked Design review, returned three alternatives on conflict and cancelled the original meeting. REST confirmed the booking and cancellation. The model adapter used mocked responses. No live model quality, Docker execution, Windows execution or public deployment is claimed. Phase 5 will add persistent conversation state and audit history. Security hardening and public deployment remain separate phases.
