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
provider supporting OpenAI-style tools and strict JSON schema responses, sets
explicit routing, enables Rahul and Priya only for the seeded demo and rebuilds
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
