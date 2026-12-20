# SlotPilot release review • 20 December 2026

## What the reviewers found

Three independent reviews examined the model path, deployment and the requirements of [Problem 2.1](https://docs.google.com/document/d/15TDBDQ6SiybdUFKgt4aY7x5npC00RFrtRDSCmr-tDcg/edit?usp=sharing). This review updates the historical Phase 5–8 reports.

| Finding | Change | How to verify |
|---|---|---|
| A one-letter title could match arbitrary text. A truncated page could conceal a duplicate. | For direct title requests, require a complete title and a unique active match on an untruncated first page. Unresolved pronouns need clarification. Complex requests require a meeting UUID. | Run tests/test_target_resolution.py. Check “Cancel it” without context and a duplicated title. |
| Emptying the key table could restore a revoked bootstrap credential. | Only an empty directory with no keys can be seeded by the gateway. Recover established accounts through the administrative key CLI. | In a disposable database, revoke the last key, restart and check for a startup error. |
| A failed service could leave the gateway returning 503 indefinitely. | A supervisor checks child processes every half second. On failure it drains requests, stops sibling services and exits unsuccessfully so a container restart policy can act. | Terminate one child process on a disposable instance. Verify the gateway exits and the application recovers under supervision. |
| Readiness probes failed on TCP resets from containers still starting. | Bound each probe and retry transient startup failures. The acceptance checks still require successful responses. | Compare the [previous run](https://github.com/AnanthKumar1810/SlotPilot/actions/runs/50520145098) with the [updated Docker jobs](https://github.com/AnanthKumar1810/SlotPilot/actions/runs/50572380603). |
| An HTTP success alone did not demonstrate SQL report correctness. | A fixture must move from upcoming to cancelled with the same UUID, title and timestamp. Invalid limits and unknown report names must return 422. | Run [the report and latency checks](../evaluation/evidence.md) against a quiet demo account. |

## Measured results

Python 3.12 and PostgreSQL 16.2 ran locally on Linux with synthetic data. The test command was `python -m pytest -q tests deploy/test_gateway.py` on an isolated migrated database. All 112 tests passed, including nine target-selection cases, five launcher checks and five intent routing checks. Starlette emitted one test-client deprecation warning. A separate process test stopped the REST child, observed the gateway exit, removed the final key from a disposable database and verified that restart refused to seed it again.

The [local gateway run](../evaluation/release-acceptance.json) passed 40 of 40 checks with zero cleanup failures. Concurrent writes to one slot produced one reservation and nine conflicts. This count is separate from pytest, and the gateway used the local planner. The [read sample](../evaluation/gateway-evidence.json) used a fresh database with three seeded identities and one cancelled fixture. Each row covers 50 measured requests after three warmups.

| Read route | Concurrent requests allowed | p50 ms | p95 ms | Errors |
|---|---:|---:|---:|---:|
| Appointments | 1 | 2.982 | 5.952 | 0 |
| Appointments | 4 | 5.764 | 14.182 | 0 |
| Upcoming report | 1 | 4.048 | 8.026 | 0 |
| Upcoming report | 4 | 10.040 | 17.025 | 0 |

On this small sample the report took longer than the appointment list at both concurrency levels. The paths differ in parsing, database roles, transaction setup and query shape. The sample cannot isolate a cause. Timings cover loopback HTTP reads, excluding queue time before dispatch. They say little about remote latency, model response time or a heavily populated calendar.

## What the live model experiment measures

**All three [CI jobs](https://github.com/AnanthKumar1810/SlotPilot/actions/runs/50573227502) passed on commit 7b904ac.** The [real Ollama job](https://github.com/AnanthKumar1810/SlotPilot/actions/runs/50573227502/job/156049739388) completed five turns in 10.754 seconds with all five proposal fields correct, two approval checkpoints, two successful read-backs and verified cleanup. The [saved JSON](../evaluation/live-model-result.json) reproduces the test output from the job log. The duration covers the complete check after model startup. It is a single observation.

The initial native tool-calling job [rejected a mismatched booking](https://github.com/AnanthKumar1810/SlotPilot/actions/runs/50572380603/job/156047422450). A [second attempt](https://github.com/AnanthKumar1810/SlotPilot/actions/runs/50572740122/job/156048196223) supplied ISO timestamps and received a request for clarification. Both stopped before a calendar mutation. No failed result counted as a pass.

The new optional mode uses AGENT_EXPLICIT_ROUTING=1 together with AGENT_MODEL and AGENT_MODEL_URL. An OpenAI-compatible provider must support JSON Schema responses. For recognized direct requests, the model chooses from the discovered tool labels and clarify. The backend binds the literal fields independently. A disagreement prevents execution. The model never receives the expected answer as a parameter. The normal proposal, approval, concurrency and verification checks still apply. Unsupported phrasing uses native function calling. Omitting the model settings selects the local grammar.

With explicit routing enabled, the [1.5B attempt](https://github.com/AnanthKumar1810/SlotPilot/actions/runs/50573016905/job/156049077053) passed the listing and booking checks. The cancellation preview returned clarify. The harness removed the fixture and verified cleanup. The next experiment uses Qwen2.5 3B in Ollama and replaces literal UUIDs with descriptive references for intent classification. The original identifiers remain in backend validation and execution. The prompt also includes clearer label definitions. Because multiple inputs changed together, this experiment cannot attribute improvement to any one change.

The scenario asks for a list, proposes a uniquely named UTC booking, approves it, asks to cancel it in the same session and approves cancellation. Two approvals reuse their stored proposals. Three decisions require model inference. The harness checks calendar state with REST and inspects the session. The JSON transcript labels the planner as model for either provider route, so keep the exact workflow configuration alongside the result. This is a narrow test of operation selection and execution. It leaves free-form argument extraction, ambiguous requests, language coverage and provider portability open.

## Deployment evidence

The [Caddy gateway job](https://github.com/AnanthKumar1810/SlotPilot/actions/runs/50572740122/job/156048196226) ran the deployment containers, restarted the gateway and verified REST and all nine MCP tools through HTTPS with a runner-local certificate authority. The first-install wrapper was checked separately with stubbed Docker and curl commands for hostname validation, secret-file permissions, command order, redirect rejection, readiness content and overwrite prevention. Public DNS, publicly trusted TLS and access from another network still require the designated host.

## Next development decisions

1. **Public reviewer access.** Put the existing stack on a persistent Docker host, configure DNS and run the [external verification procedure](../deploy/README.md). Use a short-lived demo credential and synthetic data. Verify the REST docs, MCP client initialization and saved sessions from a different network after a restart. Keep the calendar private until access controls are in place.
2. **Guest consent and privacy.** A caller with a known guest ID can currently check common availability and reserve that guest. Introduce organization membership, invitation states and expiry. Only confirmed attendance should block guest calendars. Test cross-organization denial, concurrent acceptances and declined invitations. This comes before connecting real calendars.
3. **Recovery after partial failure.** Calendar mutations and chat completion use independent transactions. A dropped response can leave the chat outcome unverified. Link a turn to its mutation receipt and add reconciliation by actor and request ID. Test by interrupting the process after commit. Recovery must find the original appointment without creating another.
4. **Model reliability.** Evaluate multiple phrasing variants, date boundaries, mixed time zones, ambiguous names and distractions in titles. Record correct tool selection, exact target, safe clarification, unnecessary writes and latency per model version. Keep approval and read-back checks mandatory. A single five-turn run cannot estimate general accuracy.
5. **Performance at scale.** Repeat the read test with 1,000 and 100,000 appointments and a fixed cancellation ratio. Compare database plans, pool wait, request latency and resident memory over time. Consider an index or cached validation of immutable SQL templates only after measuring the bottleneck. Re-run authorization and query guard tests after any change.

## Interview walkthrough

Start with two clients that both see a free slot. Explain how the database exclusion constraint decides the winner. Retry the successful write through the other interface using the same key. Show the saved receipt and one active appointment. Then request the occupied time through chat, select the second suggestion and cancel it. Read both appointments back to demonstrate that only the selected meeting changed. Finish with the cancelled report and the session trace.

## Reproducing the model configuration

On an isolated demo machine, install the Python project requirements and run the REST and MCP services and PostgreSQL as in the main README. In an activated PowerShell session for the agent, supply its database URL privately and ensure Ollama is listening on loopback. Run the following commands with port 8002 free.

```powershell
ollama pull qwen2.5:3b
$env:AGENT_MODEL = "qwen2.5:3b"
$env:AGENT_MODEL_URL = "http://127.0.0.1:11434/v1/chat/completions"
$env:AGENT_EXPLICIT_ROUTING = "1"
python -m uvicorn slotpilot.agent:app --host 127.0.0.1 --port 8002
```

In a second activated terminal with API_TOKEN set, run `python live_model_check.py`. Inspect the stage, exact proposal checks, ordered traces and cleanup. Save the output with the model version and agent configuration. To evaluate native function calling separately, restart the agent with AGENT_EXPLICIT_ROUTING set to 0 and use a fresh disposable calendar. The [workflow](../.github/workflows/slotpilot.yml) shows the isolated Linux container setup. The Windows commands are provided for reproduction and were not run here.
