# Live service acceptance benchmark

Use a quiet, disposable seeded demo with the **local planner** and the organizer's API_TOKEN. The runner sends real requests through REST, the official MCP client and the agent. It books, moves and cancels appointments. Keep it away from production calendars.

Follow the repository setup to migrate and seed PostgreSQL, start the three services and install the Python requirements. Run from the repository root with the same API_TOKEN in the environment. Leave model variables unset for this benchmark.

```sh
python evaluation/run.py --output result.json
```

Defaults are REST at localhost port 8000, MCP at port 8001 under /mcp and chat at port 8002. For remote runs, specify all three trusted endpoints. The bearer token goes to each of them.

```sh
python evaluation/run.py --api-url https://api.example.org --mcp-url https://tools.example.org/mcp --agent-url https://chat.example.org --output result.json
```

## Interpreting the result

| Group | Checks | Evidence |
|---|---:|---|
| Readiness and test window | 2 | API ready and common free time for the organizer and two seeded guests |
| Error paths | 13 | Invalid credentials, unknown records, malformed time ranges, duplicate participants, forged organizer and input limits |
| REST and MCP | 18 | Nine tools discovered, equivalent timestamp replay, conflict rollback, membership changes, availability, cancellation and slot reuse |
| Concurrent requests | 1 | Ten HTTP writes contest one time slot. Expect one 201 and nine 409 responses |
| Conversation | 6 | Ambiguity handling, verified booking, request replay, alternatives, ordinal selection and targeted cancellation |

A full pass requires 40 attempted checks, 40 passed, no failure, zero cleanup failures and exit code 0. Execution stops on the first broken dependency. Unattempted checks never contribute to the pass count. Output includes each check's elapsed wall time, which may include multiple requests. It is not a latency percentile or a measurement of live LLM quality.

Each run looks for a free day starting two weeks ahead, uses a random title and tracks returned appointment IDs. Cleanup rechecks the exact title and ID before cancelling owned appointments. Cancelled records, receipts and chat history remain. If the process loses a response or stops abruptly, inspect the test calendar for the title E2E followed by the run ID. Reset only a dedicated disposable environment between independent runs.
