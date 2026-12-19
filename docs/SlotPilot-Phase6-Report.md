# Phase 6 | Model decisions, approvals and stale data

## Evidence boundary

The model adapter, policy checks and live-provider verification command are implemented. The local verification used a simulated OpenAI-compatible HTTP provider, real PostgreSQL, the official MCP client and three live Uvicorn processes. The simulation passed all five interactions and cleaned up the fixture. It demonstrates protocol and execution correctness. It does not establish accuracy, cost or latency for an actual language model.

## Walk through one approval

1. With valid credentials the agent discovers the currently exposed tools. A static allowlist and the MCP annotations must agree on read-only, destructive and open-world behavior. A new tool cannot grant itself permission by advertising a harmless annotation.
2. The model receives the explicit resolved request, date and time, approved tool schemas and limited observations. Tool selection must contain one known function and a JSON object. Model-supplied idempotency keys and expected versions are rejected. No model prose is treated as proof of success.
3. A model-selected booking triggers an availability check. A busy interval can produce up to three alternatives. The agent retains the requested title, duration and guests for eligible follow-ups. Existing appointment edits include a snapshot of the current target. Each model write first returns a proposal and status confirm.
4. Submit the original message, request_id, session_id and exact proposal as approval only after reviewing it. PostgreSQL checks the request owner, proposal equality, latest turn and ten-minute freshness. The approved decision is executed directly without requesting a new plan. An intervening turn invalidates approval.
5. For an existing meeting, the agent checks the target again. A version derived from the reviewed appointment is compared after locking the appointment row inside the mutation transaction. This closes the gap between client-side preflight and the write. The version is a content fingerprint, not a monotonic event counter. If a meeting changed and was restored exactly, it compares equal.
6. Each mutation uses the request's retry key. A fresh MCP read must match the receipt and operation-specific fields before the runtime claims completion. An uncertain outcome is returned as unverified. A second HTTP request can recover the stored turn result.

## Run against a real model

Use a disposable seeded calendar. Start the services with AGENT_MODEL and AGENT_MODEL_URL set on the agent. Use the full OpenAI-compatible chat completions endpoint and a model supporting function calls. If required, provide AGENT_MODEL_KEY privately. Never put the provider credential in a request body or commit it. An external provider receives calendar data, so use synthetic records.

For a host-installed tool-capable Ollama model on Windows, set the following in the agent's PowerShell terminal. Replace the model placeholder with the exact installed model name.

```powershell
$env:AGENT_MODEL = "YOUR_TOOL_CAPABLE_MODEL"
$env:AGENT_MODEL_URL = "http://127.0.0.1:11434/v1/chat/completions"
python -m uvicorn slotpilot.agent:app --port 8002
```

With Docker Desktop, use host.docker.internal instead of the loopback hostname for a model running on the host. In another activated terminal with the demo API_TOKEN set, run `python live_model_check.py`. For a remote host supply --api-url and --agent-url. The command exits nonzero on wrong planner mode, wrong tool, premature write, changed target, missing history, failed cleanup or incorrect database result.

| Interaction | Required evidence |
|---|---|
| List existing meetings | Model mode, nine discovered tools, successful list operation |
| Request a uniquely named future meeting | Exact title, UTC interval and no guests, no mutation yet |
| Approve the proposed booking | Exactly one matching meeting visible through REST |
| Say Cancel it in the same session | Proposal targets the ID just created, appointment still active |
| Approve cancellation | Read-back and REST agree, at least five persisted turns |

## Results and trade-offs

93 tests passed. Four additional tests cover contradictory annotations, intervening target edits, newly occupied slots and transaction-level stale versions. The provider simulation made three model requests across the five turns. Both approvals reused their reviewed decision. The test harness checked cleanup. These are narrow correctness checks, not a general language benchmark.

The local grammar supports a deliberately limited set of commands and executes explicit writes directly. The model path requires approval. An ambiguous name must be clarified. Guest identities must be explicit UUIDs. The working state is structured and short-lived, so a model does not receive the entire session transcript. The bounds remain five planning steps, two attempts per tool and a 45-second request budget.
