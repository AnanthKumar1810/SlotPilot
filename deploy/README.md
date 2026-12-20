# Single-container deployment

Use the repository root as the Docker build context. The container starts with `python -m deploy.entrypoint`. Use a persistent PostgreSQL 16 database, a private application-to-database connection and an HTTPS ingress. Set the platform health path to `/ready`. The application binds the injected PORT on all interfaces, defaulting to 10000. Keep ports 8000–8002 private.

## Environment

| Variable | Scope |
|---|---|
| DATABASE_URL | Required PostgreSQL URL beginning with postgresql://. The bootstrap connection must own the schema or have migration privileges. Use a direct PostgreSQL endpoint for migrations. |
| API_TOKEN | Required only on first seed. Optional after provisioning. Generate a random 64-character hexadecimal value, store in the hosting secret manager and distribute only to the intended reviewer. |
| API_DATABASE_URL | Optional alternative runtime role for the REST and MCP processes. |
| AGENT_DATABASE_URL | Optional alternative runtime role for the conversation store. |
| READER_DATABASE_URL | Optional alternative role for read-only reports. |
| AGENT_MODEL, AGENT_MODEL_URL, AGENT_MODEL_KEY | Optional model configuration. Only the agent child process receives these variables. Omit all three for offline mode. |

Configure separate runtime roles with the grants in the repository where possible. Without role overrides, the application children fall back to DATABASE_URL and inherit its privileges. A process boundary within one container is not a strong isolation boundary. Restrict deployment to trusted demo participants and synthetic data.

## Startup and routing

1. A PostgreSQL advisory transaction lock serializes bootstrap. Alembic upgrades to head. The launcher seeds the three demo identities and the first organizer key only when both users and api_keys are empty. Use a dedicated database. A populated directory with zero active keys blocks startup, preserving revocation across restarts. For recovery, use a trusted administrative shell with DATABASE_URL set and run `python -m slotpilot.issue_key USER_UUID` for an existing authorized user. Save the new key privately and restart web. Never clear the user directory as a recovery step.
2. To rotate a deployed key, issue a fresh key through the existing administrative CLI and securely replace the saved secret. Merely changing API_TOKEN does not overwrite keys in the database.
3. The launcher starts three Uvicorn processes bound to loopback. The gateway waits for REST readiness, a protected MCP endpoint and agent health. A dead child triggers HTTP 503, then the supervisor drains requests, stops siblings and exits with a failure status. The deployment Compose restart policy restarts the container. Configure an equivalent restart policy on other hosts.
4. The gateway sends `/agent/*` to port 8002, `/mcp` to port 8001 and all other paths to REST on port 8000. It preserves bearer credentials and MCP request headers, applies a 128 KiB request limit and rejects cross-origin browser MCP calls. Use the exact `/mcp` path without a trailing slash. Send bearer credentials only in the Authorization header. No tokens belong in query strings, source control or public review notes.

## Verification

After deployment, check the following against your actual HTTPS hostname. In PowerShell, set BASE_URL and API_TOKEN in the local environment first. Use a separate test account for evaluation.

```powershell
$base = $env:BASE_URL.TrimEnd('/')
$headers = @{ Authorization = "Bearer $env:API_TOKEN" }
Invoke-RestMethod "$base/ready"
Invoke-RestMethod "$base/appointments?limit=2" -Headers $headers
Invoke-RestMethod "$base/agent/chat" -Method Post -Headers $headers -ContentType 'application/json' -Body '{"message":"List my meetings"}'
```

Use the official MCP Streamable HTTP client against `$base/mcp` with the same bearer header. Confirm nine tools are discoverable. Verify that missing credentials receive 401 and a foreign Origin receives 403. Test cancellation, chat continuation across a restart and a calendar conflict before sharing the URL. A working local gateway does not establish public reachability.

## Self-host with PostgreSQL and Caddy

Use a dedicated Docker Compose v2 host. Point a domain at that host and allow inbound TCP 80 and 443 for Caddy. Keep the database and application ports private. Run these commands from the repository root in Bash. Replace the example domain first. Create the secrets file once and retain a secure backup. Each generated password is independent.

```bash
umask 077
secrets_file="$HOME/slotpilot.env"
(
  set -eC
  {
    echo 'PUBLIC_HOST=calendar.example.org'
    for name in DB_PASSWORD API_PASSWORD READER_PASSWORD AGENT_PASSWORD API_TOKEN; do
      printf '%s=%s\n' "$name" "$(openssl rand -hex 32)"
    done
  } > "$secrets_file"
)
docker compose --env-file "$secrets_file" -f deploy/compose.yaml --profile setup run --build --rm provision
docker compose --env-file "$secrets_file" -f deploy/compose.yaml up -d --build web ingress
```

Run provision only on a fresh database. It migrates, applies database/grants.sql and creates three non-owner login roles. Existing roles cause setup to fail. For updates, back up the database and run only the last command. Keep the same passwords for existing volumes. Never run down with the volumes flag on a persistent deployment.

From a separate machine with Python 3.12 and requirements.txt installed, set BASE_URL to the HTTPS origin without a trailing slash. Set API_TOKEN privately for the seeded demo organizer. Run the following with model settings disabled.

```bash
python -m deploy.verify
python evaluation/run.py --api-url "$BASE_URL" --agent-url "$BASE_URL" --mcp-url "$BASE_URL/mcp" --output remote-results.json
```

The first command creates a chat history entry. The second creates and cancels synthetic records. Check all 40 outcomes and cleanup failures. Repeat verification after restarting web. If /ready stays unavailable, inspect web logs for a startup failure or a hung service. The supervisor detects exited processes. Configure external probes for hung services and restart web manually if needed. Run `python -m unittest deploy.test_gateway` for isolated checks of bootstrap and process supervision. Back up PostgreSQL before upgrades and rehearse recovery on a separate database.
