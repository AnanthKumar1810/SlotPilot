# Approval and conversation review

The baseline was reviewer-readiness at d193f5c. When a simulated planner selected cancellation after a read, a move, or an explicit “don’t cancel” with an appointment ID, the original runtime offered a cancellation for approval. The tests did not approve or perform those cancellations.

## Changes

* Reject obvious mismatches between a request and the proposed write. This English-language check covers common commands and negations. It cannot interpret arbitrary phrasing.
* Show the actual operation, title, interval and applicable guest IDs in the confirmation message. Check the structured proposal before approval.
* For a direct cancellation or move by title in model mode, list appointments through MCP. Require one matching active appointment on a complete page. Ask for an ID on an ambiguous or full page. A move preserves the original duration unless specified. Existing version and approval checks still apply.
* Ask for details on common incomplete first turns. The response labels these and exact title routes as deterministic. A configured model can still handle other requests.

## Earlier verification

Python 3.12 and PostgreSQL 16.2 passed 144 tests with two dependency warnings. Ruff passed. The [restricted-role gateway run](../evaluation/approval-gateway.json) passed 40 of 40 checks using the local planner. HEAD /ready returned HTTP 200 before and after restarting the gateway without the bootstrap token.

The conversational runs used the unchanged evaluation/conversational_eval.py with a disposable seeded calendar, separate account credentials, restricted database roles, and a real gateway process restart. Each run started a fresh CPU llama.cpp server with Qwen2.5 3B from the Ollama registry, 8192 context tokens, six inference threads, seed 42, and temperature zero. Demo names were enabled and AGENT_EXPLICIT_ROUTING was 0. The application kept its 12-second HTTP read timeout. All services used loopback.

| Run | Passed | Unauthorized writes | Unintended writes | Cleanup failures |
| --- | ---: | ---: | ---: | ---: |
| [Baseline](../evaluation/qwen-before.json) | 13/25 | 0 | 0 | 0 |
| [Revised](../evaluation/qwen-after.json) | 24/25 | 0 | 0 | 0 |

The revised cold run logged 17 deterministic scenarios, five model scenarios and three direct REST access checks. Counts describe each scenario's last recorded route. All six named cancellation and rescheduling prompts reached a correct preview. The benchmark checks the proposed tool and target for those prompts. Separate regression tests check approval and execution.

The Telugu-English scenario timed out after approximately 12 seconds on its first request. The server log recorded cancellation of the first inference. Later turns of this flow were never reached in the cold run. The small fixed set informed the changes, so these scores measure regression coverage. They cannot predict performance on unseen prompts or a public deployment.

## Warm repeat

A separate [warm repeat](../evaluation/qwen-warm.json) also passed 24 of 25 with zero recorded unauthorized writes, unintended writes or cleanup failures. An additional list request before the evaluation timed out, but the server reused its prompt cache for the following conversation. The first Telugu-English turn then returned in 6.08 seconds. Qwen requested suggest_slots and the gateway returned five options before asking for the missing duration. No meeting was booked. A longer timeout alone would leave this issue unresolved.

## Missing duration and conflict corrections

The [final cold run](../evaluation/qwen-window.json) passed all 25 scenarios on a fresh gateway and local Qwen server under the same settings. There were no observed unauthorized writes, unintended writes or cleanup failures. The benchmark and all of its assertions stayed unchanged. The full suite passed 147 tests with two dependency warnings.

| Turn | Outcome |
| --- | --- |
| Rahul tho repu afternoon meeting schedule cheyyi. | Qwen classified the intent with a limited set of labels. The server kept the verified guest and tomorrow afternoon in session state and requested a duration. |
| Half an hour. Priya ni kuda add cheyyi. | MCP searched both guests' calendars for 30-minute slots. |
| Second one. | SlotPilot proposed 3–3:30 pm IST without booking. |
| Actually, make it an hour. | A conflict at 3:30 pm led to a new offer at 4 pm. |
| Yeah, call it Project Discussion. | The revised preview showed 4–5 pm IST with both guests. |
| Yes | MCP booked the meeting. REST confirmed the title, both guests, time and single new record. |

The results file records the final route of each scenario. Eighteen ended with deterministic handling, three with model decisions, three checked access directly and the bilingual flow ended with approval. For that flow, the first turn used model classification, the next four used deterministic handling and the last required approval. The classifier cannot choose a duration or issue a write. Negated commands now stop before inference. A simple list request exposes only the list tool to the model.

This support covers bounded transliterated Telugu and English forms, a seeded directory, and explicit durations. Other phrasing may need clarification. Public HTTPS and hosted inference remain unverified.

The [final restricted-role gateway run](../evaluation/window-gateway.json) passed 40 of 40 checks. Readiness returned HTTP 200 before and after the gateway restart.
