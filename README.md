# SlotPilot 0.1 · Scheduling backend

A local, single-organizer appointment service for the Domesly Track 2.1 assignment. Start with the working HTTP flow before adding an MCP client. This checkpoint is for development only.

## Run on Windows 11 with Docker Desktop

In PowerShell, open the extracted SlotPilot directory. Generate two independent secrets for this terminal. Keep this terminal open for subsequent commands.

```powershell
$env:DB_PASSWORD = python -c "import secrets;print(secrets.token_hex(24))"
$env:API_TOKEN = python -c "import secrets;print(secrets.token_hex(32))"
docker compose up --build -d api
docker compose logs api
Invoke-RestMethod http://127.0.0.1:8000/ready
python smoke.py
```

Wait for startup before checking readiness. The API container runs migrations and seeds three demo users. Open http://127.0.0.1:8000/docs and paste the value of $env:API_TOKEN into Authorize. The database volume persists across restarts. Keep the same DB_PASSWORD for that volume, using a private password manager. Changing the environment variable alone cannot rotate an existing database password.

Run tests in an isolated temporary database and stop the stack when finished.

```powershell
docker compose --profile test run --build --rm tests
docker compose --profile test down
```

## Direct setup with Python 3.12 and PostgreSQL 16

Create an empty disposable database named slotpilot_test owned by a local development role with permission to create tables and types. Set DATABASE_URL to its connection URL using your own credentials. URL-encode any special characters. The test suite requires a database name ending in _test. Use a separate database for real development.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-test.txt
$env:DATABASE_URL = "postgresql://USER:PASSWORD@127.0.0.1:5432/slotpilot_test"
$env:ORGANIZER_ID = "00000000-0000-0000-0000-000000000001"
$env:API_TOKEN = python -c "import secrets;print(secrets.token_hex(32))"
python -m alembic upgrade head
python -m pytest -q
python -m slotpilot.seed
python -m uvicorn slotpilot.api:app
```

Run python smoke.py in a second terminal with the same API_TOKEN. It books a demo meeting, checks a conflict, moves the meeting and cancels it. It leaves a cancelled record. Use only on local demo data. Alembic downgrade to base deletes the tables and is only for disposable databases.

## Learn the backend in three passes

1. **Database** — Read db/versions in revision order, then run python -m pytest -q tests/test_schema.py. One meeting has a reservation per participant. The exclusion constraint rejects rows where the same person has overlapping active time ranges. The interval includes the start and excludes the end, so 15:00–15:45 and 15:45–16:00 can coexist. A deferred foreign key allows the appointment to be inserted first and requires an organizer reservation by commit.
2. **Scheduling** — Read slotpilot/scheduling.py alongside tests/test_scheduling.py. The service converts aware times to UTC, locks participants in stable order, inserts the appointment and reservations in one transaction, then returns the stored record. A failed move rolls back the meeting and every reservation. Cancellation keeps history and releases the slot. The API and future MCP adapter must call these same functions.
3. **HTTP** — Read slotpilot/api.py, tests/test_api.py and smoke.py. The server maps a bearer token to a fixed organizer. POST /appointments creates a meeting. GET, PATCH and DELETE /appointments/{id} fetch, move and cancel it. Missing or invalid tokens return 401, inaccessible meetings 404, conflicts 409 and invalid inputs 422. GET /health checks the process. GET /ready checks the database and organizer. The pool allows eight connections per process.

Try this POST body in Swagger. The guest is Rahul. Priya's UUID ends in 3. The organizer is added automatically.

```json
{
  "title": "API review",
  "starts_at": "2035-05-01T15:00:00+05:30",
  "ends_at": "2035-05-01T15:45:00+05:30",
  "member_ids": ["00000000-0000-0000-0000-000000000002"]
}
```

**Mentor exercise** — Book an adjacent meeting, then try moving the first into the second. After the 409, fetch the first appointment and verify it still begins at 09:30 UTC. Explain why checking availability before inserting would allow two clients to see the same free slot. Read tests/test_race.py for a simultaneous 20-connection example.

## Verification and boundaries

On December 17, 2026, a clean Linux Python 3.12 environment with PostgreSQL 16.2 passed 15 tests. The breakdown was 5 schema, 5 scheduling, 4 HTTP adapter and 1 concurrent booking test. The race used 20 independent PostgreSQL connections, two organizers and one shared guest. One booking committed, 19 conflicted and exactly two reservations remained. This is a correctness test, not a throughput benchmark.

Alembic upgrade, downgrade to base and re-upgrade succeeded on a disposable database. Seeding twice succeeded. Live Uvicorn smoke responses were 200, 201, 200, 409, 200 and 200. Ruff passed. Starlette emitted a deprecation warning for the HTTPX test client. Docker Compose YAML parsed, but Docker execution and Windows commands remain unverified.

Review identified missing organizer coverage for direct database writes and UTC conversion overflow. Migration 0002 and regression tests address both. Runtime SQL uses bound parameters. SQLAlchemy drives Alembic, while the service uses pooled psycopg and fixed SQL. There is no arbitrary SQL endpoint.

**Before public deployment** replace demo identity and database owner permissions with individual authentication and least-privilege roles. Add rate limiting, audit records and idempotency. A repeated booking currently receives a scheduling conflict, not replay of the original response.

## Remaining phases

- Phase 2 adds listing, membership changes, availability and alternatives, with scheduling and API tests.
- Phase 3 exposes the same operations through MCP and checks REST/MCP parity.
- Phase 4 adds the bounded agent loop, persistent conversation state, tool traces, database access restrictions and validation.
- Phase 5 adds end-to-end evaluations, full Compose stack and verified public endpoints.

[Read the Phase 1 engineering report](docs/SlotPilot-Phase1-Report.md)
