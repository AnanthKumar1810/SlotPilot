# Phase 3 | REST and Model Context Protocol

SlotPilot now exposes the scheduling service through two independent processes. An HTTP client and an MCP client can operate on the same appointment. Both use the same PostgreSQL tables and the same Python scheduling functions. This phase supplies the tools that an agent will select in Phase 4.

## Reproduce the live check

With both servers running locally and API_TOKEN available, run `python -m slotpilot.demo` in the configured virtual environment. With Compose, run the client on the host with the project dependencies installed. The script books 15 minutes seven days ahead, so use a demo account with that time free. It cancels its own meeting and leaves a cancelled history record.

1. The official Python SDK initializes an authenticated Streamable HTTP client and discovers nine tools.
2. REST creates an appointment with a unique Idempotency-Key.
3. MCP calls book_appointment with the same arguments and idempotency_key. The demo compares the complete result with the REST response, including the appointment ID.
4. MCP cancels the meeting. A fresh REST GET must agree with the returned cancellation. Cleanup repeats cancellation safely.

## Interface map

| MCP tool | REST equivalent | Inputs |
|---|---|---|
| book_appointment | POST /appointments | title, starts_at, ends_at, optional member_ids |
| get_appointment | GET /appointments/{id} | appointment_id |
| list_appointments | GET /appointments | include_cancelled, limit, offset |
| reschedule_appointment | PATCH /appointments/{id} | appointment_id, starts_at, ends_at |
| cancel_appointment | DELETE /appointments/{id} | appointment_id |
| add_member | POST /appointments/{id}/members | appointment_id, member_id |
| remove_member | DELETE /appointments/{id}/members/{member_id} | appointment_id, member_id |
| check_availability | POST /availability | starts_at, ends_at, optional member_ids, duration_minutes, limit |
| suggest_slots | POST /availability | Same window, highlighting suggestions |

Both availability tools return the same free/busy snapshot and suggestions. A suggestion does not hold a slot. List results appear under the appointments key in MCP. Tool results include JSON text and structuredContent. Supply a bearer token as an HTTP header on every request. Do not pass credentials or an organizer ID as tool arguments.

## Review walkthrough

Start in slotpilot/tools.py. Follow book_appointment into execute and dispatch in slotpilot/mcp_server.py. The transport looks up the bearer token and binds the organizer only for that request. Synchronous PostgreSQL operations run in worker threads. Each process has its own bounded pool. The access.mutate function fingerprints the shared operation and normalized arguments, so an equivalent retry through either interface finds the same receipt. The PostgreSQL exclusion constraint handles different requests competing for a participant.

The mentor proposed testing the same instant expressed in IST and UTC. The replay test now does that. Independent review flagged numeric timestamps, which could silently be interpreted as Unix time. Both interfaces now require date-time strings with explicit offsets for JSON input. The tests also exercise forged identity fields, null guest lists, boolean durations, concurrent organizers, token rotation and duplicate authorization headers.

**Error handling.** Missing or invalid credentials receive HTTP 401. Tool failures set isError and provide status and detail in structuredContent. Examples include 404 for an inaccessible appointment, 409 for a conflict and 422 for invalid arguments. The MCP adapter suppresses raw database exception text.

## Verification and limits

On Linux with Python 3.12, PostgreSQL 16.2 and mcp 1.30.0, all 47 tests passed, including 11 new protocol tests. Run `python -m pytest -q tests/test_mcp.py` with a migrated disposable database ending in _test. These tests use a real MCP listener and the REST test client. The separate two-process demo also passed. Ruff passed. The existing Starlette HTTPX test client raised one deprecation warning.

Compose YAML parsed successfully. Docker and Windows runtime checks remain outstanding. The SDK restricts hosts and origins to loopback by default. Before connecting a future agent container by service name, explicitly allow the intended internal host while retaining host validation. The demo assumes trusted participants. Public deployment, consent controls, database role isolation, the LLM loop, memory and durable execution traces are outside this checkpoint.
