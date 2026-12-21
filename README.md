<div align="center">

# SlotPilot

**Schedule meetings by text or voice in English and Telugu.**<br />
Book a meeting, change its duration, or add someone by name. Review the change before it reaches your calendar.

[Live demo](https://slotpilot-review-5ysi.onrender.com/) · [Two-minute walkthrough](#try-slotpilot) · [Local setup](#run-the-backend) · [API docs](https://slotpilot-review-5ysi.onrender.com/docs) · [Calendar roadmap](#calendar-integrations)

[![CI for reviewer-readiness](https://github.com/AnanthKumar1810/SlotPilot/actions/workflows/slotpilot.yml/badge.svg?branch=reviewer-readiness)](https://github.com/AnanthKumar1810/SlotPilot/actions/workflows/slotpilot.yml?query=branch%3Areviewer-readiness)
![Python](https://img.shields.io/badge/Python-3.12-3776AB)
![FastAPI](https://img.shields.io/badge/API-FastAPI-009688)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1)

</div>

> **[Try SlotPilot in your browser](https://slotpilot-review-5ysi.onrender.com/)** with a private guest calendar and fictional data. No sign-in or API keys required. The first load can take about a minute.

## Try SlotPilot

The quickest way to test SlotPilot is to change your mind **after** a booking. Wait for **Guest calendar**, then send these messages one at a time.

| You say | What to look for |
| --- | --- |
| “Book a meeting with Rahul tomorrow at 3 PM for 30 minutes.” | A proposal for 3:00–3:30 PM IST appears. Nothing is booked yet. |
| “I approve.” | One meeting with Rahul appears on the calendar. |
| “Change that to one hour.” | SlotPilot keeps Rahul and the start time, then proposes a 4:00 PM finish. |
| “Reject it.” | The original meeting still ends at 3:30 PM. There’s no second booking. |

If 3 PM is busy, choose another start time with an hour free and adjust the times above. A suggested slot stays open to other bookings until you approve.

### Voice and memory

Choose **Voice → Enable hands-free** and allow microphone access. The first use downloads about 47 MB for local English wake detection and transcript previews. Keep the tab visible.

- Wait for **Standby** and say “Hey SlotPilot.” You can also click **Standby**. For Telugu, wait for **Listening** before saying “రేపు మధ్యాహ్నం మూడు గంటలకు రాహుల్‌తో ముప్పై నిమిషాల మీటింగ్ పెట్టు.”
- Pause to submit. Interrupt a spoken reply to correct a detail. Check the participant, date and duration before saying “Approve it” or “Reject it.” After 20 seconds of silence, use the wake phrase again.
- Active voice requests use Gnani for transcription and spoken replies. Gemini receives requests and relevant calendar context. A device voice can provide fallback playback. The optional browser recognizer may send standby audio to its provider.

| Mode | Storage and access |
| --- | --- |
| **Guest calendar** | Each fresh session gets a fictional calendar in PostgreSQL. Access lasts 30 minutes. Reloading without saved memory starts over. A gateway restart ends temporary access. |
| **Memory → Enable memory** | Saves the calendar, preferences, pending changes and up to 100 exchanges for 30 days from activation. A secure cookie restores them in the same browser profile. Memory stores text, not recordings. |
| **Organizer** | Requires the organizer’s SlotPilot token. Uses the REST and MCP scheduling backend. Guest proposals never change this calendar. |

Use saved memory only on a trusted browser profile. Choose **Clear memory → Delete saved data** before deleting cookies. Clearing cookies alone loses access to the snapshot.

Each guest session allows 30 chat requests including approvals, 60 successful transcriptions, 20 spoken replies and 120 calendar reads. Chat and speech also share per-process limits of 60 requests per minute and 360 per hour. Failed clips can use shared capacity.

## Calendar integrations

**Available today**

 SlotPilot uses its own PostgreSQL calendars. The demo stays separate from your personal and work events.

**Planned support for Google Calendar and Microsoft Outlook**

We plan to connect SlotPilot to your existing accounts so you can keep using your usual calendar. For example, “Move my review with Priya to Friday” would update the existing invitation in the calendar you selected.

1. **Connect an account.** Sign in through OAuth, choose a calendar and grant access to check availability. Request write access only when you want SlotPilot to make changes.
2. **Find a time.** Check busy periods through the [Google Calendar API](https://developers.google.com/workspace/calendar/api/v3/reference) or [Microsoft Graph](https://learn.microsoft.com/en-us/graph/api/calendar-getschedule?view=graph-rest-1.0) for Microsoft 365 work and school accounts. Show alternatives when a time is taken and flag anyone whose availability is unknown.
3. **Review and save.** Show the calendar, attendees and time zone. After approval, recheck the slot and create, update or cancel the event through the provider. Keep its event ID so follow-up edits target the same invitation.
4. **Handle outside edits.** If someone changes the event in Google Calendar or Outlook, fetch the latest version and ask for a fresh review before overwriting it.

Microsoft Graph’s `getSchedule` method doesn’t support personal Outlook accounts. We’ll evaluate a separate way to check availability for those accounts.

## Developer guide

Applications use REST and agents use nine Model Context Protocol (MCP) tools. Both call the same Python scheduling service. PostgreSQL prevents overlapping bookings for each participant, even when two clients compete for the same slot.

**You are on the full application branch.** This branch includes the web workspace, voice controls, guest calendars and the organizer backend. The [original backend branch](https://github.com/AnanthKumar1810/SlotPilot/tree/main) has its own setup guide.

| I want to… | Start here | What I need |
| --- | --- | --- |
| Try a conversation | [Two-minute walkthrough](#try-slotpilot) | A browser and fictional meeting details |
| Run REST, MCP and chat | [Backend quickstart](#run-the-backend) | Git, Docker Compose v2 and Python 3.12 |
| Run the voice workspace | [Local workspace](#run-the-web-workspace) | Docker, Gemini and Gnani keys |
| Build a client | [Interface reference](#interface-reference) | A bearer token for the target environment |
| Review the implementation | [Architecture](#architecture) · [Tests](#verification) · [Code map](#code-map) | A disposable database for write tests |

## Run the backend

This starts PostgreSQL 16, FastAPI, the MCP server and the organizer chat service on your machine. It works without a model key. The root Compose stack serves API documentation on port 8000. For the browser app, follow [Run the web workspace](#run-the-web-workspace).

### 1. Clone and configure

Run these commands in PowerShell or Bash. Use Python 3.12 as `python` and start Docker Desktop or Docker Engine first.

```sh
git clone --branch reviewer-readiness https://github.com/AnanthKumar1810/SlotPilot.git
cd SlotPilot
docker compose version
python -c "import secrets; d=secrets.token_hex(24); f=open('.env','x'); print('DB_PASSWORD='+d,'API_TOKEN='+secrets.token_hex(32),sep=chr(10),file=f); f.close()"
```

The last command creates an ignored `.env` file with two independent secrets and refuses to overwrite it. If you already have one, check the two values and skip generation. Keep `DB_PASSWORD` with its database volume. Changing the file alone cannot rotate an existing PostgreSQL password. Shell variables take precedence over `.env`.

### 2. Start and check the services

```sh
docker compose -f compose.yaml config --quiet
docker compose -f compose.yaml up --build -d --wait api mcp agent
docker compose -f compose.yaml ps
```

On startup, `api` runs Alembic migrations and seeds a fictional organizer, Rahul and Priya. Wait for the services to become healthy.

| Service | Local address | First check |
| --- | --- | --- |
| REST | [Swagger UI](http://127.0.0.1:8000/docs) | [Readiness](http://127.0.0.1:8000/ready) returns HTTP 200. |
| MCP | `http://127.0.0.1:8001/mcp` | Connect with Streamable HTTP and discover nine tools. |
| Agent | [Chat API](http://127.0.0.1:8002/docs) | [Health](http://127.0.0.1:8002/health) returns HTTP 200. |

### 3. Make an authenticated request

Open Swagger UI, select **Authorize**, and paste just the value of `API_TOKEN` from your local `.env`. Execute `GET /appointments`. An empty list is a valid first result. For a command-line check, run this from the repository root. It uses the token already inside the API container.

```sh
docker compose exec -T api python -c "import os,urllib.request as u; r=u.Request('http://127.0.0.1:8000/appointments?limit=2',headers={'Authorization':'Bearer '+os.environ['API_TOKEN']}); print(u.urlopen(r,timeout=5).read().decode())"
```

To exercise a write, use `POST /appointments` in Swagger. Supply a fresh `Idempotency-Key` such as `review-001` and this body.

```json
{
  "title": "API review",
  "starts_at": "2035-05-01T15:00:00+05:30",
  "ends_at": "2035-05-01T15:45:00+05:30",
  "member_ids": ["00000000-0000-0000-0000-000000000002"]
}
```

The organizer is included automatically. The UUID ending in `2` belongs to Rahul. Priya’s ends in `3`.

1. Copy the returned appointment ID. Repeat the same request with the same key and check that the ID stays the same.
2. Repeat with a **new** key. Expect HTTP 409 because the participants are busy.
3. Use `DELETE /appointments/{appointment_id}` with the original ID to cancel. List with `include_cancelled=true` to inspect the history.

Stop the local services with `docker compose down`. This keeps the named database volume. Avoid `down -v` unless you intend to delete that data.

## Run the web workspace

Use this path on `reviewer-readiness` if you want the same browser interface locally. Complete step 1 above. The gateway starts its own REST, MCP and agent processes, so you only need the Compose database. The commands below assume the default Compose project name `slotpilot`.

1. Add these lines to your private `.env`. Replace each placeholder. For `DATABASE_URL`, paste the same hexadecimal password generated in step 1. Docker’s `--env-file` does not expand shell variables.

```dotenv
DATABASE_URL=postgresql://slotpilot:YOUR_DB_PASSWORD@db:5432/slotpilot
AGENT_MODEL=gemini-3.1-flash-lite
AGENT_MODEL_URL=https://generativelanguage.googleapis.com/v1beta/openai/chat/completions
AGENT_MODEL_KEY=YOUR_GEMINI_KEY
GNANI_API_KEY=YOUR_GNANI_KEY
SLOTPILOT_DEMO_NAMES=1
```

2. Run in the repository root. Stop any standalone API processes using this database first.

```sh
docker compose stop api mcp agent
docker compose up -d --wait db
docker build --target gateway -t slotpilot-gateway .
docker run --rm --name slotpilot-workspace --network slotpilot_default --env-file .env -p 127.0.0.1:10000:10000 slotpilot-gateway
```

3. Open [the local workspace](http://localhost:10000/) and check [readiness](http://localhost:10000/ready). Keep the terminal open. Press Ctrl+C to stop the gateway. Use `docker compose down` to stop the database.

Both provider keys are required to start a guest session, including text-only guest chat. The organizer service can run without them. Use only a dedicated development database here because this single-container example uses its owner connection. For separate runtime roles, use the deployment stack.

### Alternative setup

<details>
<summary>Run the three Python services without Docker</summary>

Create and activate a Python 3.12 virtual environment. Set `DATABASE_URL` to a dedicated PostgreSQL 16 database owned by a development role and export a random `API_TOKEN`. Use the same environment in each terminal. A connection string has the form `postgresql://USER:PASSWORD@127.0.0.1:5432/slotpilot_dev`.

```sh
python -m pip install -r requirements-test.txt
python -m alembic upgrade head
python -m slotpilot.seed
```

Run one command per terminal, in order. Leave the Docker services stopped to avoid port conflicts.

```sh
python -m uvicorn slotpilot.api:app --host 127.0.0.1 --port 8000
python -m uvicorn slotpilot.mcp_server:create_app --factory --host 127.0.0.1 --port 8001
python -m uvicorn slotpilot.agent:app --host 127.0.0.1 --port 8002
```

For `python -m pytest -q tests`, switch to a separate disposable database whose name ends in `_test` and migrate it first. Never point the tests at the hosted database.

</details>

## Architecture

```mermaid
flowchart TD
    Browser["Guest text or voice"] --> Guest["Guest planner and approval"]
    Guest --> Sandbox[("Isolated guest calendars")]
    Guest <--> Gemini["Gemini"]
    Browser <--> Speech["Gateway and Gnani speech"]
    Client["Application"] --> REST["REST API"]
    Chat["Organizer chat"] --> Agent["Planner and approval checks"]
    Agent --> MCP["MCP server"]
    External["MCP client"] --> MCP
    REST --> Core["Scheduling service"]
    MCP --> Core
    Core --> DB[("Appointments and reservations")]
    Agent <--> History[("Conversation state and traces")]
```

**Two clients, one booking rule.** The organizer agent discovers and calls tools using the caller’s credentials. Direct REST and MCP requests can write immediately. Model-proposed changes require approval. The offline planner supports a limited grammar and can execute explicit commands directly.

**Why overlapping requests cannot both win.** The service converts timezone-aware input to UTC and locks participants in a consistent order. A transaction writes the appointment and one reservation per participant. A PostgreSQL exclusion constraint rejects overlapping active reservations for the same person. Intervals include the start and exclude the end, so a 3:45 PM meeting can follow one ending at 3:45 PM.

**How retries work.** Send the same `Idempotency-Key`, operation, target and body after a network failure. A matching retry returns the stored result, even if the meeting has changed since then. Fetch the appointment for current state. Reusing a key with a different request returns 409. A failed write leaves no successful receipt.

## Interface reference

| Service | Hosted endpoint | Access |
| --- | --- | --- |
| Status and schema | [Readiness](https://slotpilot-review-5ysi.onrender.com/ready) · [OpenAPI JSON](https://slotpilot-review-5ysi.onrender.com/openapi.json) | Public |
| REST | [Interactive docs](https://slotpilot-review-5ysi.onrender.com/docs) | Public docs, authenticated scheduling |
| MCP | `https://slotpilot-review-5ysi.onrender.com/mcp` | Authenticated MCP client |
| Organizer chat | `POST https://slotpilot-review-5ysi.onrender.com/agent/chat` | Organizer credential |

The browser guest session does not authorize direct organizer calls. Use local credentials against localhost only. For hosted testing, request a credential privately from the operator. Never paste a provider API key into the workspace.

Use `Authorization: Bearer <token>` for protected operations. A browser visit to `/mcp` without credentials can return 401. To exercise MCP, choose **Streamable HTTP**, supply the URL and authorization header, then initialize the session and list tools.

| Action | REST | MCP tool |
| --- | --- | --- |
| Book | `POST /appointments` | `book_appointment` |
| Read one | `GET /appointments/{id}` | `get_appointment` |
| List | `GET /appointments` | `list_appointments` |
| Move | `PATCH /appointments/{id}` | `reschedule_appointment` |
| Cancel | `DELETE /appointments/{id}` | `cancel_appointment` |
| Invite | `POST /appointments/{id}/members` | `add_member` |
| Remove | `DELETE /appointments/{id}/members/{member_id}` | `remove_member` |
| Check a window | `POST /availability` | `check_availability` |
| Find openings | `POST /availability` with `duration_minutes` | `suggest_slots` |

An availability query checks the organizer and up to 50 guests across at most 31 days. The `available` flag describes the **whole window**. A busy window can still contain shorter openings. Appointments can last up to 24 hours.

Invited participants can read a meeting and leave via `DELETE /appointments/{id}/members/me` or `remove_member` with their own ID. Other edits require the organizer.

**Optional reviewer credential.** A separately issued reviewer key grants REST and MCP scheduling access to the isolated `sp_review` schema for 72 hours from initialization. Restarting does not extend it. It does not grant organizer chat or reports. The gateway takes a digest in `SLOTPILOT_REVIEW_SHA256`. See [review access](slotpilot/review_access.py) for the exact checks.

### Organizer chat

Authorize separately in the [agent docs](http://127.0.0.1:8002/docs). Send `POST /agent/chat` with the following JSON.

```json
{"message": "List my meetings"}
```

Return the response’s `session_id` on subsequent turns. Inspect `GET /agent/sessions/{session_id}` for the ordered trace. For a model proposal, review the tool and arguments before returning the matching approval. See the [agent protocol](docs/SlotPilot-Phase4-Report.md) and [memory and reports](docs/SlotPilot-Phase5-Report.md).

To enable a model, set `AGENT_MODEL`, `AGENT_MODEL_URL` (the full OpenAI-compatible chat completions endpoint) and `AGENT_MODEL_KEY` in `.env`, then run `docker compose up -d agent`. Leave them unset for deterministic local evaluation. Use fictional data because the model provider receives conversation context.

## Verification

Run the container suite against a disposable `slotpilot_test` database. The test profile uses temporary storage separate from the development volume.

```sh
docker compose --profile test run --build --rm tests
```

For the cross-interface checks, keep the three local services running. Install the client dependencies on the host and export the same `API_TOKEN` into the shell that runs the demos. Python scripts do not automatically read the Compose `.env` file.

<details>
<summary>PowerShell setup</summary>

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
$env:API_TOKEN = ((Get-Content .env | Where-Object { $_ -match '^API_TOKEN=' }) -split '=', 2)[1]
```

</details>

<details>
<summary>Bash setup</summary>

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
export API_TOKEN="$(sed -n 's/^API_TOKEN=//p' .env)"
```

</details>

| Command | What it checks |
| --- | --- |
| `python smoke.py` | Create, conflict, move and cancel through REST |
| `python -m slotpilot.demo` | Discover nine tools, retry a REST booking through MCP, cancel through MCP and verify through REST |
| `python -m slotpilot.agent_demo` | Follow a local scheduling conversation through conflict recovery |
| `python evaluation/run.py --output result.json` | Exercise REST, MCP, agent sessions and concurrent bookings on a quiet, seeded calendar |

These checks write sample appointments and leave history. Run them only on a disposable instance with the local planner. See the [evaluation guide](evaluation/README.md) for endpoint overrides and cleanup.

### Conversation tests

The [conversation suite](deploy/conversation_matrix.py) runs 100 scenarios in each of three conditions — memory off, memory on and a service restart with saved memory. It checks follow-up edits, participant changes, conflict resolution and recovery with controlled model responses and transcripts.

[All 300 scenarios passed on `72037cf`](https://github.com/AnanthKumar1810/SlotPilot/actions/runs/50710923087). To assess microphone accuracy and response time, try the [voice walkthrough](#voice-and-memory) on the target device.

### Recorded results

| Evidence | Scope |
| --- | --- |
| [Gateway acceptance](evaluation/release-acceptance.json) | 40 of 40 checks passed using the local planner, with zero cleanup failures. |
| [Model experiment](evaluation/live-model-result.json) | A constrained five-turn Qwen 2.5 3B run with explicit routing. |
| [Conversation benchmark](evaluation/qwen-window.json) | 25 of 25 defined scenarios passed locally using a mix of Qwen, deterministic routing and access checks. |

These are saved runs. For the current branch, check the [workflow history](https://github.com/AnanthKumar1810/SlotPilot/actions?query=branch%3Areviewer-readiness). Test microphone recognition separately on the intended device.

## Deployment

The [Render Blueprint](render.yaml) targets `reviewer-readiness` with automatic deployments disabled. Follow the [Render guide](deploy/RENDER.md), provide `AGENT_MODEL_KEY` and add `GNANI_API_KEY` to the web service environment. Deploy the intended commit explicitly. Check [readiness](https://slotpilot-review-5ysi.onrender.com/ready), then exercise the guest flow and authenticated endpoints separately. The [review checklist](deploy/REVIEW.md) covers hosted verification.

For a dedicated Docker host, follow the [gateway runbook](deploy/README.md). The [deployment stack](deploy/compose.yaml) uses Caddy for HTTPS and separate PostgreSQL roles for API writes, reports and agent state. Expose only the ingress. Keep database credentials and provider keys in server-side secret storage.

The seeded directory is designed for trusted testing. A user with a valid key and a known participant ID can reserve that person’s time without a separate invitation acceptance step. Do not load personal or company calendars into the demo.

## Troubleshooting

| Symptom | Next check |
| --- | --- |
| Compose reports a missing value | Run from the directory containing `compose.yaml` and `.env`. Check `DB_PASSWORD` and `API_TOKEN`. |
| Localhost refuses the connection | Run `docker compose ps -a` and `docker compose logs --tail 60 db api mcp agent`. Look for a port collision or a failed migration. Redact secrets before sharing logs. |
| Database authentication fails after a restart | Restore the password associated with the existing volume. Regenerating `.env` cannot change that password. |
| HTTP 401 or 404 | Check the bearer credential, target environment and meeting ownership. A valid token does not grant access to every appointment. |
| HTTP 409 or 422 | For 409, check overlapping participants and reused request keys. For 422, check timestamps, offsets and required fields in Swagger. |
| **Local only**, 429 or 503 | Check that both guest provider keys are set, the service is ready and the session has quota. Wait before retrying a rate-limited request. |
| Mic stays in standby | Wait for the initial download, allow the correct input device, then click **Standby** to wake manually. Test text separately to isolate audio issues. |

## Code map

| Start with | What to follow |
| --- | --- |
| [API](slotpilot/api.py) · [MCP tools](slotpilot/tools.py) | Trace one request from its transport to the shared service. |
| [Scheduling](slotpilot/scheduling.py) · [Availability](slotpilot/availability.py) | Follow the locks, reservation writes and search for open intervals. |
| [Migrations](db/versions) · [Race tests](tests/test_race.py) | Compare the database constraints with concurrent requests. |
| [Agent runtime](slotpilot/runtime.py) · [Memory](slotpilot/memory.py) · [Guardrails](slotpilot/guardrails.py) | Inspect tool selection, session recovery and restricted reports. |
| [Web client](deploy/web) · [Guest planner](deploy/guest.py) · [Storage](deploy/guest_store.py) · [Memory](deploy/memory.py) | Follow browser state, temporary calendars and optional snapshots separately from organizer tools. |
| [Workflow](.github/workflows/slotpilot.yml) · [Evaluation](evaluation) | Compare service tests, the model run and the gateway checks. |

### Engineering records

Read the design in order or jump to the change you are investigating.

- **Storage and interfaces** — [Schema](docs/SlotPilot-Phase1-Report.md) · [MCP and REST parity](docs/SlotPilot-Phase3-Report.md)
- **Conversation** — [Agent](docs/SlotPilot-Phase4-Report.md) · [State and SQL controls](docs/SlotPilot-Phase5-Report.md) · [Model and approval](docs/SlotPilot-Phase6-Report.md)
- **Delivery** — [Acceptance](docs/SlotPilot-Phase7-Report.md) · [Gateway](docs/SlotPilot-Phase8-Report.md) · [Release review](docs/Release-review.md)

[Back to top](#slotpilot)
