# SlotPilot 0.8 · Scheduling agent, REST and MCP

## [Open the interactive workspace](https://slotpilot-review-5ysi.onrender.com/)

Open the workspace and wait for **Guest calendar**. Each page load starts a private temporary calendar with fictional meetings. Type “Book a meeting with Rahul tomorrow at 3 PM for 30 minutes.” Review the time and approve. No sign-in or personal keys are needed. Gemini interprets requests. The server checks availability and applies only the latest approved proposal. Guest changes never modify the organizer calendar.

Each guest session lasts 30 minutes and permits 30 chat requests including approvals, 60 successful transcriptions, 20 spoken replies and 120 calendar reads. The single gateway process caps shared guest requests for chat and speech at 60 per minute and 360 per hour. Unclear or failed clips count toward shared capacity only. The conversation retains the latest approved event and recent turns for edits such as “Change the meeting with Rahul to one hour.” A new conversation clears this context. Reloading starts a new session. The Docker gateway stores each temporary calendar in PostgreSQL (reviewer_calendars). Approved changes commit before success is returned. Refresh reads the calendar from PostgreSQL. Access tokens, pending proposals and quotas stay in process memory, so a restart ends access. Expired rows are swept every minute and on startup. This isolated guest planner does not use organizer REST or MCP tools. Use fictional information only.

### Optional saved calendar

Use **Memory → Enable memory** on a trusted browser profile. This saves the current review calendar, conversation, pending proposals and up to 100 exchanges for 30 days from activation. Reload to resume, even after the 30-minute session ends. A new conversation resets the active draft on the next turn. Recent history remains available through **Memory on**. To permanently remove saved data choose **Clear memory → Delete saved data** before clearing cookies. Temporary mode remains the default.

The browser holds a Secure, HttpOnly, SameSite=Strict cookie. PostgreSQL stores a digest and a versioned snapshot. Anyone using this browser profile can resume the calendar. There is no account recovery or cross-device sync. Memory stores transcribed text, never audio. Relevant earlier exchanges, meeting details and preferences can go to Gemini. Default duration fills missing lengths and preferred hours guide suggestions in IST. Explicit times take precedence. A proposal still needs approval after reopening. Stale tabs must reload. Organizer data is separate.

Try “Move yesterday’s meeting with Rahul to Friday and include Priya.” SlotPilot matches the original calendar event and preserves its time and duration when available. If multiple meetings match, give the title and time.

### Voice

Select **Voice → Enable hands-free** and allow microphone access. The first use downloads about 47 MB for local English wake detection and transcript previews. Say “Hey SlotPilot, schedule a meeting with Rahul.” Pause briefly to send. Interrupt the reply with “Tomorrow at three PM for thirty minutes.” Review the proposal, then say “approve it”, “yes”, “go ahead” or “avunu” to confirm. Say “reject it”, “no” or “vaddu” to discard. No click is needed. If you see Standby, say “Hey SlotPilot” before your decision. Unclear audio asks for a repeat and leaves the proposal pending. Guest replies use Telugu templates for Telugu script and common transliterated phrases such as “repu”. After 20 seconds of silence say the wake phrase again. For Telugu, say the English wake phrase first and wait for Listening. The standby label also works as a manual wake button.

Active utterances and replies go to Gnani. Gemini receives requests, recent context and guest meeting titles, times and participants. Audio playback can fall back to a device voice. The optional browser speech engine may process standby speech online. Headphones help prevent feedback. The local fallback is labeled **Local only** when guest startup fails.

The **Organizer** button is separate and requires the private organizer API_TOKEN for persistent REST and MCP-backed scheduling. Never enter Gemini or Gnani provider keys in the workspace.

The interface ships with the Docker gateway. A local development server on the individual REST port only serves the API. For browser regression instructions see [the reviewer test](evaluation/reviewer_ui.py).

## Reviewer quick start

[REST docs](https://slotpilot-review-5ysi.onrender.com/docs) · [Readiness](https://slotpilot-review-5ysi.onrender.com/ready) · [OpenAPI](https://slotpilot-review-5ysi.onrender.com/openapi.json)

| Interface | Endpoint |
| --- | --- |
| MCP Streamable HTTP | `https://slotpilot-review-5ysi.onrender.com/mcp` |
| Agent chat (POST) | `https://slotpilot-review-5ysi.onrender.com/agent/chat` |

The free demo can take a minute to wake up. Check readiness first.
Use the organizer token supplied privately by the operator. MCP requires an
authenticated client. An anonymous browser request should return 401.
Use synthetic calendar data only.


For local Docker Desktop setup see [Windows](#run-on-windows-11-with-docker-desktop).
For hosted inference and two-account testing see [the release checklist](deploy/REVIEW.md).
For a temporary [Render deployment with Gemini and optional voice input](deploy/RENDER.md), use the reviewer-readiness branch.

Run in Bash. Paste the organizer token at the hidden prompt.

```bash
export BASE_URL=https://slotpilot-review-5ysi.onrender.com
read -rs -p "Organizer token: " API_TOKEN; echo
curl -fsS "$BASE_URL/ready"
curl -fsS -H "Authorization: Bearer $API_TOKEN" "$BASE_URL/appointments?limit=2"
curl -fsS -H "Authorization: Bearer $API_TOKEN" "$BASE_URL/reports/upcoming?limit=2"
curl -fsS -H "Authorization: Bearer $API_TOKEN" -H 'Content-Type: application/json' \
  -d '{"message":"List my meetings"}' "$BASE_URL/agent/chat"
```

Try “Find a 45-minute slot with Rahul and Priya tomorrow afternoon, then book the second one”
on the seeded, model-enabled demo. Review the actual participant IDs and times before approving.
This pattern uses deterministic matching and MCP availability. It does not measure LLM quality.
The demo name mapping is opt-in. Use UUIDs for other guests.
### Local verification and deployment status

Start with `compose.yaml` for local development. The compatibility file
`docker-compose.yml` includes it. Use `deploy/compose.yaml` for the separate
public gateway stack. See [.env.example](.env.example) for variable names.
Set DB_PASSWORD and API_TOKEN to unique random values before starting.

```bash
docker compose -f compose.yaml up -d --build --wait api mcp agent
```

Use http://127.0.0.1:8000/docs and http://127.0.0.1:8002/docs on the Docker
machine. Port 8001 serves MCP clients. Use `docker compose -f compose.yaml ps -a`
and `docker compose -f compose.yaml logs --tail 60 api mcp agent` if startup fails.
Never regenerate DB_PASSWORD for an existing database volume.

Invited guests can read their meetings over REST and MCP, including the title
and guest IDs. To leave use DELETE /appointments/{id}/members/me or the MCP
remove_member tool with your own UUID. Other edits and reports remain
organizer-only. The Python read helpers retain owner-only defaults for internal
calls and expose participant reads via invited=True. A repeated move to the
current interval returns 409 unless replayed with the original idempotency key.

Model mode sends up to six recent turns and structured scheduling fields to the
configured provider. Use fictional data only. A draft can be edited for 15 minutes.
Only the latest proposal can be approved within 10 minutes. A fresh "yes" or
"avunu" uses the same checks as explicit approval. Responses identify the route
as local, deterministic, explicit_routed, model or approval. Offline grammar
can still execute direct commands without confirmation.

The [approval review](docs/Approval-review.md) covers the confirmation messages,
title matching and [25/25 local conversation results](evaluation/qwen-window.json).
The six-turn Telugu-English scenario used Qwen for intent classification, then
session state and MCP for scheduling. Demo name lookup requires SLOTPILOT_DEMO_NAMES=1.
The benchmark covers specific phrases and synthetic users.

Local verification used Python 3.12 and PostgreSQL 16.2. The full suite reported
`147 passed, 2 warnings in 20.58s`. Ruff passed. Docker Compose 2.39.4 validated
both configurations without a running Docker daemon. [40 gateway checks](evaluation/release-acceptance.json)
passed with zero cleanup failures using the local planner. The same checks
passed with restricted roles. HEAD /ready returned 200 before and after a
gateway process restart without the bootstrap token.

[Baseline](evaluation/report-baseline.json) and [updated](evaluation/gateway-evidence.json)
loopback samples each used 50 reads per path and concurrency setting.
For /reports/upcoming, median latency went from 3.753 to 3.097 ms with one
client and from 9.178 to 6.577 ms with four. These are single-run observations.

[Conversation harness results](evaluation/scripted-conversation-result.json)
cover 25 cases using scripted provider responses with a real database, MCP
and gateway restart. They exercise the test harness and application logic only.
On December 20, 2026, deployment a9e5506 passed external HTTPS checks for
readiness, docs, OpenAPI, anonymous access rejection and MCP origin rejection.
The optional SLOTPILOT_VERIFY_DEMO=1 startup check ran inside the deployed
gateway with an organizer token. It verified a REST read, discovery of nine
MCP tools, an MCP list call, Gemini 3.1 Flash-Lite meeting lookup and chat
history. Disable the check after use to avoid a model request on every startup.
The 25-scenario results above are local. The full hosted conversation suite,
authenticated external MCP writes and Windows startup remain unverified.
See [the live benchmark procedure](deploy/REVIEW.md#conversation-evaluation-on-an-isolated-gateway).


This local build extends the [Phase 1 checkpoint](docs/SlotPilot-Phase1-Report.md). Apply Alembic revision 0004 before starting. The scheduling API now supports multiple organizers, membership and availability. It is intended for a trusted shared demo directory. Anyone with a valid key and a known participant UUID can query common free time and reserve that participant. Invitations do not request consent. Keep the demo private.

## Reviewer guide

| Phase | Key change | Evidence |
|---|---|---|
| [5](docs/SlotPilot-Phase5-Report.md) | Persistent conversation state and scoped SQL reports | 16 new tests, 89 total |
| [6](docs/SlotPilot-Phase6-Report.md) | Model tool selection, approval and conflict checks | 93 tests and a five-turn simulated provider run |
| [7](docs/SlotPilot-Phase7-Report.md) | Cross-interface checks and booking race | [40/40 direct](evaluation/local-results.json) |
| [8](docs/SlotPilot-Phase8-Report.md) | Single gateway, role separation and restart verification | [40/40 through the gateway](evaluation/gateway-results.json) |

### December 20 verification

See the [release review](docs/Release-review.md) for follow-up fixes, [40 gateway outcomes](evaluation/release-acceptance.json), [200 timed reads](evaluation/gateway-evidence.json) and a prioritized development plan. The two acceptance routes exercise the same scenarios with the local planner. All three [GitHub jobs](https://github.com/AnanthKumar1810/SlotPilot/actions/runs/50573227502) passed on commit 7b904ac, covering Compose, the gateway with local TLS, and a [five-turn Ollama run](evaluation/live-model-result.json). That run used Qwen2.5 3B with AGENT_EXPLICIT_ROUTING=1. The model selects an operation and code preserves the literal fields. Free-form native tool calling failed earlier trials. See the [configuration and limits](docs/Release-review.md#what-the-live-model-experiment-measures).

For a **fresh dedicated Docker host** with a domain already pointing to it and ports 80 and 443 free, run `bash scripts/launch-demo.sh your.actual.domain` once from the repository root. This creates a private $HOME/slotpilot.env, provisions PostgreSQL, starts Caddy and the gateway, checks public readiness and runs authenticated checks internally. The script refuses to replace an existing environment. See [deployment and recovery](deploy/README.md) for upgrades and external verification. If setup stops, keep the secret file and inspect Compose logs before resuming. Protect the file and share only an individual demo credential through a private channel. Public hosting requires an independently verified endpoint.

Each tool trace now records its purpose, attempt and outcome. For example, a local booking checks availability, executes a change and reads back its target. The session endpoint returns this ordered trace after a restart. A model-selected write must also pass approval, including a target snapshot for edits.

### Three-minute demo after local setup

1. Run `python -m slotpilot.demo` to compare a REST write with its MCP retry and read the cancellation through both interfaces.
2. Run `python -m slotpilot.agent_demo` on a fresh demo calendar to show a booking, collision, alternative slots and cancellation.
3. Run `python evaluation/run.py --output result.json` and inspect the race and conversation checks. Ten competing requests should produce one success and nine conflicts. The final cancellation must affect the selected alternative alone. See the [evaluation guide](evaluation/README.md).

Use synthetic records. These commands leave history. Model mode has a separate [verification procedure](docs/SlotPilot-Phase6-Report.md).

## Local chat quick start

The [agent walkthrough](docs/SlotPilot-Phase4-Report.md) covers the chat API, exact example commands, provider settings, approval and verification. The agent runs at http://127.0.0.1:8002/docs and calls the MCP server. Local mode uses a limited command grammar. An optional OpenAI-compatible model can select tools and propose changes. Return the session_id on follow-up requests. See the [Phase 5 memory and guardrail report](docs/SlotPilot-Phase5-Report.md).

Start the services below. With the requirements installed on the host, run `python -m slotpilot.agent_demo` from this directory with API_TOKEN set. It books a meeting, asks for the same slot, checks alternatives and cancels the original booking. Use a trusted demo calendar.

## REST and MCP

Use the [Phase 3 engineering report](docs/SlotPilot-Phase3-Report.md) for all nine tools, their REST equivalents, review findings and test results. The local REST documentation is at http://127.0.0.1:8000/docs and the Streamable HTTP endpoint is http://127.0.0.1:8001/mcp. Both use the same bearer credentials. The MCP endpoint requires an MCP client.

After the setup below, run `python -m slotpilot.demo` on the host with project dependencies installed and API_TOKEN set. It creates a meeting through REST, retries it through MCP and verifies the cancellation across both interfaces. It leaves a cancelled record.

## Scheduling operations

| Operation | Behavior |
|---|---|
| GET /appointments | Lists meetings you organize or attend, sorted by start then ID. Defaults to active only, limit 50, offset 0. Use include_cancelled=true for history. |
| POST /appointments/{id}/members | Send {"member_id":"00000000-0000-0000-0000-000000000002"} to invite Rahul. A busy or duplicate guest returns 409. |
| DELETE /appointments/{id}/members/me | Leave as a guest. Only an organizer can remove someone else. |
| DELETE /appointments/{id}/members/{member_id} | Removes a guest and releases their reservation. The organizer cannot be removed. |
| POST /availability | Takes a JSON body to keep guest lists out of URLs. Returns whole-window availability and the earliest non-overlapping suggestions. |

Bookings last at most 24 hours. Cancelled meetings cannot be edited. Queries check the organizer and up to 50 unique guests over at most 31 days. A suggestion does not reserve the slot. Only a successful write does. For example, try this request at /docs after booking the 15:00 demo below.

```json
{
  "starts_at":"2035-05-01T15:00:00+05:30",
  "ends_at":"2035-05-01T17:00:00+05:30",
  "member_ids":["00000000-0000-0000-0000-000000000002"],
  "duration_minutes":30,
  "limit":3
}
```

With only the 15:00–15:45 meeting booked, the first suggestion starts at 15:45 IST (10:15 UTC). The available field means the entire window is free, independent of whether a requested duration fits.

## Identity and retries

Seed uses API_TOKEN for the first demo account. Running seed again restores that configured key. Never use demo seeding in production. For a second actor run python -m slotpilot.issue_key 00000000-0000-0000-0000-000000000002 in the configured virtual environment or prefix with docker compose exec api. Save the printed secret privately. Running the command again revokes the previous key. Only a SHA-256 digest is stored in api_keys. Use a fresh high-entropy secret per actor.

Use an optional Idempotency-Key header on every mutation. Use 1–128 characters drawn from letters, digits, period, underscore, tilde and hyphen. Retry the same operation, target and body with the same key after a network failure. The transaction commits both the mutation and its receipt. Matching retries return the original snapshot even if the appointment has since changed. Fetch the appointment to see current state. Reusing a key for a different operation or payload returns 409. Failed writes do not consume the key. Receipts are retained indefinitely in this local build.

## Run on Windows 11 with Docker Desktop

In PowerShell, open the extracted SlotPilot directory. Generate two independent secrets for this terminal. Keep this terminal open for subsequent commands.

```powershell
$env:DB_PASSWORD = python -c "import secrets;print(secrets.token_hex(24))"
$env:API_TOKEN = python -c "import secrets;print(secrets.token_hex(32))"
docker compose up --build -d api mcp agent
docker compose logs api mcp agent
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
$env:API_TOKEN = python -c "import secrets;print(secrets.token_hex(32))"
python -m alembic upgrade head
python -m pytest -q
python -m slotpilot.seed
python -m uvicorn slotpilot.api:app
```

For direct setup, open another terminal with the same virtual environment and DATABASE_URL. Start the MCP service with the following command.

```powershell
python -m uvicorn slotpilot.mcp_server:create_app --factory --host 127.0.0.1 --port 8001
```

Start the agent in another activated terminal. Set DATABASE_URL for conversation storage in that process.

```powershell
python -m uvicorn slotpilot.agent:app --host 127.0.0.1 --port 8002
```

Run python smoke.py in a separate terminal with the same API_TOKEN. It books a demo meeting, checks a conflict, moves the meeting and cancels it. It leaves a cancelled record. Use only on local demo data. Alembic downgrade to base deletes the tables and is only for disposable databases.

## Learn the backend in three passes

1. **Database** — Read db/versions in revision order, then run python -m pytest -q tests/test_schema.py. One meeting has a reservation per participant. The exclusion constraint rejects rows where the same person has overlapping active time ranges. The interval includes the start and excludes the end, so 15:00–15:45 and 15:45–16:00 can coexist. A deferred foreign key allows the appointment to be inserted first and requires an organizer reservation by commit.
2. **Scheduling** — Read slotpilot/scheduling.py alongside tests/test_scheduling.py. The service converts aware times to UTC, locks participants in stable order, inserts the appointment and reservations in one transaction, then returns the stored record. A failed move rolls back the meeting and every reservation. Cancellation keeps history and releases the slot. The REST and MCP adapters call these same functions.
3. **HTTP** — Read slotpilot/api.py, tests/test_api.py and smoke.py. The server looks up each key digest to identify its organizer. POST /appointments creates a meeting. GET, PATCH and DELETE /appointments/{id} fetch, move and cancel it. Missing or invalid tokens return 401, inaccessible meetings 404, conflicts 409 and invalid inputs 422. GET /health checks the process. GET /ready checks the schema and presence of a key. The pool allows eight connections per process.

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

## Verification

At the previous checkpoint, 112 tests passed locally with `python -m pytest -q tests deploy/test_gateway.py`, including 11 MCP protocol tests and 26 Phase 4 cases, with Python 3.12 and PostgreSQL 16.2. Phase 1 coverage remains, with 10 membership/list tests, 4 availability tests and 7 additional HTTP integration tests. The integration suite covers rotation, identity isolation, changed payloads, replay after cancellation, failed writes, 10 concurrent retries, a simultaneous invite and move, and window limits. Run python -m pytest -q after applying migrations on an isolated database whose name ends in _test.

Alembic reversal and fresh upgrade, repeat seeding, Ruff, live Uvicorn CRUD, listing and availability checks passed. Starlette reported a test-client deprecation warning. Docker was tested on Linux CI. Windows execution is unverified. Remaining work includes rate limiting, scoped participant access, receipt retention policy and public deployment. The separate deployment stack uses restricted runtime database roles.
