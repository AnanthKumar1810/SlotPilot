# Hosted reviewer checklist

Use a dedicated, empty demo calendar with fictional records. The demo supports
owner-scoped mutations. It does not provide tenant separation or guest consent.
Model prompts may include scheduling details. Only select a provider you trust.

## On a fresh Linux Docker host

Set DNS first and allow inbound 80/443. Use Docker Compose 2.20+.
From the repository root in a clean terminal, replace the example hostname.

```bash
bash scripts/launch-demo.sh appointments.example.org
bash scripts/hosted.sh
```

The first command installs Caddy, PostgreSQL and the gateway. Do not rerun it
against an existing install. See [upgrades](README.md) instead. The second prompts
for an HTTPS chat completions endpoint, model ID and hidden key. It requires a
provider supporting OpenAI-style tool calls, disables
explicit routing by default, enables Rahul and Priya only for the seeded demo and rebuilds
the gateway. The provider gets a 3-second connection timeout, 12-second transport
timeouts and 15 seconds per planning call. The agent loop has a 45-second deadline.
The model can still return invalid responses. Verify with the actual provider.
Protect both the environment and rollback file and avoid printing Compose config.

Use the API_TOKEN from the private server environment as the organizer. To issue
a second key for the synthetic Rahul account, run the following once in a private
terminal. This rotates any existing key for that demo account.

```bash
docker compose --env-file "$HOME/slotpilot.env" -f deploy/compose.yaml exec -T web \
  python -m slotpilot.issue_key 00000000-0000-0000-0000-000000000002
```

## From a separate Windows computer

Use Python 3.12 and a new PowerShell session. Replace the origin. Never share
the model key, environment file or second test credential with reviewers.

```powershell
py -3.12 -m venv .venv
$python = ".\.venv\Scripts\python.exe"
& $python -m pip install -r requirements.txt
$env:BASE_URL = "https://appointments.example.org"
$env:API_TOKEN = [System.Net.NetworkCredential]::new("", (Read-Host "Organizer key" -AsSecureString)).Password
$env:SECOND_TOKEN = [System.Net.NetworkCredential]::new("", (Read-Host "Second key" -AsSecureString)).Password
& $python -m deploy.verify
& $python -m deploy.reviewer
& $python live_model_check.py --api-url $env:BASE_URL --agent-url $env:BASE_URL
Remove-Item Env:API_TOKEN, Env:SECOND_TOKEN
```

Check each command's exit status before proceeding. The reviewer probe books and
cancels one synthetic meeting, checks conflicts and access through both interfaces,
then tests a private session. It needs two free 45-minute slots between noon and
5 pm IST tomorrow. At its pause, restart the gateway on the **dedicated demo host**.

```bash
docker compose --env-file "$HOME/slotpilot.env" -f deploy/compose.yaml restart web
```

Wait until /ready returns 200, then resume the external probe. It checks the
stored proposal and sends another turn. A probe alone cannot prove a restart.
Check server logs. The final model script independently books and cancels a test
appointment. Cancelled records and chat audit entries remain.

## Manual conversation

Use a fresh session, then keep its session_id and use a new request_id per turn.
For a confirm response, inspect proposal, then resend the same message and IDs
with approval equal to that proposal. Never automatically approve unknown changes.

1. Find a 45-minute slot with Rahul and Priya tomorrow afternoon.
2. Please book the second one. Check both IDs and the second start time.
3. Actually, shift it to Friday at 4 pm. Check the same meeting and duration.
4. Could you call it off? Check the cancelled record via REST.

Try different wording and unavailable times as well. Morning means 9 am to noon,
afternoon means noon to 5 pm, all in Asia/Kolkata. Only the seeded demo maps
Rahul and Priya to fixed UUIDs. Other names in this slot-search pattern require
clarification. In offline mode a separate explicit booking can execute immediately.

## Submission

After external checks pass, record the verified origin and commit in the README.
Send the repository URL, REST docs, MCP URL, chat URL and setup steps to the
assessor. Supply a temporary demo credential privately and rotate it after review.

## Conversation evaluation on an isolated gateway

Use a fresh, dedicated seeded directory with empty organizer, Rahul and Priya
calendars. The benchmark creates and cancels fixtures and retains audit entries.
Run it separately from the reviewer probe. Enable SLOTPILOT_DEMO_NAMES=1 and
use native model routing (AGENT_EXPLICIT_ROUTING=0). Issue a token for Priya
with the same command as for Rahul above, substituting the UUID ending in 3.
Keep both keys private. Set BASE_URL, API_TOKEN and PRIYA_TOKEN on the client.
Supply AGENT_MODEL and AGENT_EXPLICIT_ROUTING on the client as test metadata.
The evaluator cannot authenticate the server's provider identity.

```powershell
$env:PRIYA_TOKEN = [System.Net.NetworkCredential]::new("", (Read-Host "Priya key" -AsSecureString)).Password
& $python evaluation/conversational_eval.py --empty-demo --pause-for-restart --output conversation.json
Remove-Item Env:PRIYA_TOKEN
```

Follow the restart procedure above at the prompt. A skipped restart prevents a
full score. Inspect server logs to confirm the restart and provider calls.
The test offers two 30-minute slots starting at 14:30 and 15:00 IST. Priya has
a reservation at 15:30, so extending the second slot requires a new proposal
at 16:00. The client validates times, title and participants before saying yes.
It compares active calendar snapshots for unexpected edits. This cannot detect
transient changes that are undone between reads. Elapsed times include REST
checks and the manual pause on the restart case.

## Conversation release check

Use a disposable PostgreSQL database whose name ends in `_test`. Set
`DATABASE_URL` for that database only. The suite initializes its two guest
tables and inserts synthetic calendar records. Discard the database after use.
Run from the repository root with the test dependencies and Node 22.12+.

```sh
python -m deploy.conversation_matrix
node --test deploy/web/*.test.mjs
```

The Python command runs ten cases each for field collection, duration edits,
attendees, combined edits, time and meeting choices, stale approvals, recall,
multi-meeting conversations, failure recovery and spoken decisions.
Each case runs in three modes.

- **off** verifies a fresh calendar on reload.
- **on** reopens the saved calendar using the same browser cookie and checks
  that clearing memory invalidates the old cookie.
- **restart** also terminates the app worker at a conversation checkpoint,
  starts a fresh worker and reopens using only the cookie. It checks session,
  pending proposal and calendar before continuing.

Require 300 passes and zero failures. These checks exercise the HTTP handlers
through Starlette TestClient and PostgreSQL. The planner uses fixed intent
responses. The spoken decision cases use finalized transcripts and the
application's JavaScript classifier. Run a separate live voice check for
provider changes and a physical microphone check for acoustic performance.

The visible history includes drafts and rejections. Scheduling recall only
uses the latest calendar row for each distinct approved meeting represented
in the last 100 exchanges. Cancelled meetings and unapproved proposals do
not contribute to the duration statistics. A preference set explicitly in
Memory remains separate from these statistics.
