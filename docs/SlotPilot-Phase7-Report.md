# Phase 7 | End-to-end acceptance and repeatability

## Measured result

**40 of 40 checks passed. Zero cleanup failures.** The captured [machine-readable report](../evaluation/local-results.json) lists the time, name and outcome of each scenario. Run ID 5c76c3a4886b4d8e8bfd85f5f33533e3 used PostgreSQL 16.2 and three independent HTTP services on Linux. The local command planner was enabled. No language model was queried during those 40 checks.

The 93 pytest cases test smaller boundaries, including individual database states and simulated faults. The 40 checks exercise deployed processes over loopback. They overlap by design and should be reported separately.

| Area | Checks | Required evidence |
|---|---:|---|
| Readiness and test calendar | 2 | Database readiness and a suitable common free interval |
| Failure handling | 13 | Rejected credentials, invalid intervals, unknown IDs and invalid participants |
| REST and MCP | 18 | Discovery of nine tools, matching records, safe retries, guest edits, rollback, cancellation and reuse |
| Race | 1 | Ten simultaneous HTTP attempts produce exactly one creation and nine conflicts |
| Agent | 6 | Clarification, verified booking, retry, conflict alternatives, second-option selection and targeted cancellation |

## Why these checks matter

A successful HTTP response alone cannot prove that an agent booked the right meeting. The runner compares returned identifiers and times, reads committed records via REST after MCP changes and verifies that cancelling the selected alternative leaves the original booking active. The race counts actual response statuses rather than relying on timing. The conversation tests reuse the same session ID across independent requests.

The harness searches for a free window two weeks ahead and assigns a unique title. Cleanup checks ownership by matching the fixture title and returned ID before attempting cancellation. Previously cancelled records, chat history and receipts remain for inspection. This is a destructive test for its own synthetic records. Run it only on a dedicated demo database. A failed dependency stops later scenarios, so always inspect attempted and cleanup_failures as well as passed.

## Reproduce

1. Install the project requirements on the host. Set API_TOKEN and DB_PASSWORD to separate random demo values. Leave the model settings empty.
2. Run `docker compose --profile test run --build --rm tests` for the isolated database suite.
3. Run `docker compose up --build -d --wait api mcp agent`. The API migrates and seeds PostgreSQL. MCP waits for REST readiness. Chat waits for MCP startup.
4. Run `python evaluation/run.py --output result.json`. Use the [evaluation guide](../evaluation/README.md) to point all three interfaces at a public HTTPS sandbox.
5. For a separate test of model planning, start the model-enabled agent and run `python live_model_check.py` with the same dedicated demo account. A failure here must be reported independently of the local planner checks.

## Automation and limits

The included workflow builds both Docker targets, runs the tests, starts Compose and exports the acceptance results. A separate job is designed to start an isolated Ollama instance and run the model check against a synthetic calendar. It does not receive a personal API key. A model can fail tool selection even when all deterministic scenarios pass. Inspect the actual workflow run before claiming Docker or provider success.

Local YAML parsing passed. Docker was unavailable in the development environment. The captured results are neither a public endpoint test nor production latency figures. Per-check elapsed milliseconds can include multiple calls. A defensible latency benchmark would need repeated runs with fixed network, database size and model configuration.
