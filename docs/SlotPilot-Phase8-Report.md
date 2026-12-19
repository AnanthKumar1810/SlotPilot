# Phase 8 | Deployment, recovery and reviewer handoff

## Release status

The application gateway passed the same 40 checks as the direct services. It also passed an authenticated smoke test on both sides of a process restart. These checks ran locally against PostgreSQL 16.2. The Docker image, Caddy HTTPS route, external network and a real tool-calling model still need verification. There is no public deployment URL in this report.

## What ships

The gateway build target runs Python as UID 10001. The launcher takes an advisory lock during migration, upgrades the dedicated database and seeds three synthetic users and one organizer credential only when the key table is empty. A restart preserves existing keys. Changing API_TOKEN alone will not rotate a saved key.

The deployment Compose file adds a persistent PostgreSQL volume and Caddy ingress. One-time provisioning creates sp_api for calendar operations, sp_agent for authentication and conversation state, and sp_reader for reports. The launcher retains migration access and gives each child only its configured connection settings. A shared container provides limited process isolation. Without the role overrides, the standalone launcher falls back to the migration connection.

| Request | Destination | Evidence to inspect |
|---|---|---|
| GET /ready | REST on 8000 | Schema and key readiness, gateway child status |
| GET /appointments | REST on 8000 | Organizer-scoped records with bearer authentication |
| GET /reports/upcoming | REST and reader role | Bounded, read-only calendar report |
| POST /mcp | MCP on 8001 | Nine tools and an authenticated calendar read |
| POST /agent/chat | Agent on 8002 | Verified result and session ID |
| GET /agent/sessions/{id} | Agent on 8002 | Persisted turns for the caller |

Only ingress should face the internet. The Python gateway binds to PORT, default 10000. Application processes listen on loopback. Requests have a 128 KiB limit. The gateway rejects multiple authorization headers and mismatched MCP browser origins. It forwards an explicit set of headers and disables response caching. Protect the public endpoint with host-level rate limits before wider use.

## Evidence and interpretation

Run 9b4a322c06c54a6880dd38b50fe7a4b8 recorded 40 attempted checks, 40 successes and zero cleanup failures. The [gateway results](../evaluation/gateway-results.json) cover the same scenarios as Phase 7 with a single base URL. The ten-way race produced one booking and nine conflicts. A repeated test of the same scenarios through another route increases confidence in routing and grants. It does not double the number of distinct scenarios.

The smoke command checked readiness, anonymous REST and MCP rejection, a rejected foreign Origin, authenticated reads, nine-tool discovery, a tool call, chat and saved history. A separate continuity test booked a 15-minute meeting named Restart test for tomorrow at 9 PM. After stopping and restarting the gateway and children with the database intact, the original session resolved Cancel it and returned the expected title and cancelled state. This tests application restart recovery. A database restore and a host reboot remain untested.

The full suite passed 93 tests with one Starlette test-client deprecation warning. Ruff and dependency consistency checks passed. The local PostgreSQL fixture used trusted loopback authentication with distinct database roles. That validates SQL permissions independently of password authentication. Compose and workflow YAML parsed locally. The workflow includes a fresh provisioning job with two gateway checks across a restart. Inspect CI logs before claiming a successful container run.

## Specialist review and recovery

Review identified two operational pitfalls. First, the restricted logins must exist before starting web. The [deployment guide](../deploy/README.md) now separates one-time setup from routine upgrades. Second, a dead child produces HTTP 503 while the parent may remain alive. Check the logs, fix the cause and restart web. A process restart policy alone will miss this condition. For unattended operation, configure an external readiness monitor and a restart action.

On a failed or uncertain calendar mutation, inspect the current appointment and original request ID before trying again. Back up the database before migrations. Rolling the code back does not automatically roll the schema back. Reversing revision 0004 would erase chat history.

## Handoff checklist

1. Use a dedicated host with persistent storage and a domain. Keep secrets outside Git. Provision once and start web and ingress as described in the deployment guide.
2. From a separate machine, verify HTTPS and run python -m deploy.verify with BASE_URL and API_TOKEN. Run the acceptance suite against the same origin with the local planner and save its JSON.
3. Enable a tool-capable provider against a synthetic calendar. Run live_model_check.py and retain the five-turn result separately. Review target IDs, approval behavior and cleanup.
4. Share the repository, tested HTTPS address, REST documentation path and MCP endpoint with the reviewer. Exchange any temporary demo credential privately and rotate it after review. Never publish a bearer token.
