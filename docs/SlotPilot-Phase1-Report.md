# SlotPilot | Phase 1 engineering report

**17 December 2026 · Domesly Track 2.1 · Local backend checkpoint**

A single organizer can book, retrieve, move and cancel an appointment through HTTP. PostgreSQL reserves every participant’s time and rejects overlaps. The 15 automated tests passed on a fresh test database. This checkpoint covers the scheduling foundation. The MCP server, natural-language agent and public deployment are still pending.

## 1. What the user can do

| Request | Effect | Expected response |
|---|---|---|
| POST /appointments | Create one appointment with up to 50 guests | 201 and stored booking |
| GET /appointments/{id} | Read an appointment owned by the configured organizer | 200 or 404 |
| PATCH /appointments/{id} | Replace both timestamps and move all reservations together | 200 or 409 on conflict |
| DELETE /appointments/{id} | Mark cancelled and release every reserved slot | 200, repeatable |
| GET /health and GET /ready | Check the process, then the database and seeded organizer | 200 when healthy and ready |

The local API maps one bearer token to one organizer. Missing or incorrect credentials return 401. Invalid requests such as a time without a UTC offset return 422. Swagger UI is available at /docs. The README includes PowerShell instructions and a sample request.

## 2. Trace one booking

Suppose the organizer invites Rahul from 15:00 to 15:45 IST.

1. **HTTP layer** — slotpilot/api.py checks the token and request shape. The server supplies the organizer ID. A client cannot override it in the body.
2. **Service** — slotpilot/scheduling.py converts the interval to 09:30–10:15 UTC. It rejects duplicate guests and invalid durations, then locks participant rows in a consistent order.
3. **Database** — One transaction inserts one appointment and two reservations. The database rejects an overlapping meeting for either person. A follow-up meeting starting exactly at 15:45 IST is allowed.
4. **Change** — Moving the appointment updates all reservations through a cascading foreign key. A conflict rolls back the move, preserving the old slot. Cancellation releases both slots while retaining the appointment.

## 3. Database and implementation choices

| Component | Responsibility |
|---|---|
| users | UUID, unique email and timezone |
| appointments | Organizer, title, interval and cancellation state |
| reservations | One row per participant per meeting, including the organizer |
| Migration 0001 | Creates the tables and a GiST exclusion constraint on active participant and time ranges |
| Migration 0002 | Requires an organizer reservation by transaction commit, even after a direct SQL change |

FastAPI uses a bounded psycopg pool of up to eight connections per process. Application queries use fixed SQL and bound values. SQLAlchemy runs Alembic migrations. PostgreSQL enforces conflicts even if two clients both believe a slot is free.

## 4. Evidence and review

| Test file | Passed | Coverage |
|---|---:|---|
| tests/test_schema.py | 5 | Duration, adjacent slots, overlap, cancellation consistency and organizer integrity |
| tests/test_scheduling.py | 5 | Booking, ownership, invalid inputs, conflict recovery and rescheduling |
| tests/test_api.py | 4 | Authentication, health, request validation, lifecycle and timestamp underflow |
| tests/test_race.py | 1 | Simultaneous attempts through independent database connections |
| **Total** | **15** | **No failures** |

**Concurrency result.** Twenty independent database connections attempted the same slot with two organizers and one shared guest. One booking committed, 19 returned scheduling conflicts and two reservations remained. This checks a particular race. It does not measure HTTP throughput.

**Review fixes.** A reviewer reproduced an extreme timezone conversion that caused an internal error. The service now rejects it as invalid input. A second finding showed that direct SQL could remove the organizer’s reservation. Migration 0002 closes that gap. Both fixes have regression tests.

**Verification.** Python 3.12 and PostgreSQL 16.2 on Linux. The original run covered migration reversal and reapplication, repeat seeding and live Uvicorn responses of 200, 201, 200, 409, 200 and 200 for readiness, creation, retrieval, conflict, move and cancellation. The 22 original archive entries matched the workspace byte for byte before this report was added. A fresh database rerun passed all 15 tests and Ruff. Starlette reported one test-client deprecation warning. Docker Compose and Windows execution remain unverified.

## 5. How to reproduce and what remains

Follow README.md to configure a disposable database ending in _test. Run python -m alembic upgrade head, then python -m pytest -q. Run smoke.py against the local seeded server to observe the HTTP flow. It leaves a cancelled demo record.

Phase 2 will add member changes, listing, availability, alternative times, individual credentials and retry protection. Later phases cover MCP, persistent conversation state, agent execution, audit trails, database role separation, deployment and end-to-end evaluations. Do not expose this single-token development build publicly.
