# Report lifecycle and read latency

Use an isolated, quiet demo account with fewer than 100 future and 100 cancelled records and a free 15-minute window 28 days ahead. Use the project Python environment with requirements.txt installed. From the repository root, set BASE_URL to the trusted HTTPS gateway origin or http://127.0.0.1:10000 for local testing. Set API_TOKEN privately to the demo organizer credential.

```sh
python evaluation/evidence.py --samples 50 --output evidence.json
```

The script creates one synthetic meeting, matches its UUID and start time in the upcoming report, cancels it, and checks its transition to the cancelled report. An invalid limit and unknown report must return 422. A cancelled record and creation receipt remain. After interruption or failed cleanup, inspect the calendar for the title Evidence followed by the output run ID. Only cancel the matching synthetic record.

Each HTTP GET route runs separately with concurrency caps of one and four. Each batch uses three sequential warmups followed by the requested number of reads (4–500, default 50). Timings use the client monotonic clock from request dispatch to full response receipt over a shared HTTP client. They exclude waiting for a concurrency slot and JSON validation. Successful reads require HTTP 200 and a JSON array. The reported p50 and p95 use nearest rank on successful reads in milliseconds. Any error fails the run. Check the exit code, passed flag, all four checks, cancellation and zero errors in each batch.

Record host, database size, client location and network alongside results. Run with the same fixture size for comparisons. This is a small gateway read sample. It cannot establish model latency, sustained production throughput or memory stability.
