# Local pipeline lab

This first vertical slice ingests CSV sales into DuckDB. A conversation agent can launch a durable local job after contract approval, check progress, and resume a clarification. The normal run verifies the current starting candidate. A failed candidate triggers a real Codex coding turn. The demo seeds an isolated candidate with a known bad deduplication rule.

## Set up

On the Mac, use Python 3.9+ with pip and a signed-in Codex CLI on PATH for automatic repair. The verifier runs entirely on the Mac. Repair sends the approved example contract, candidate SQL and failure details to the configured Codex service.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
./pipe check sales
./pipe verify sales
.venv/bin/python -m unittest discover -s tests -v
```

## Use the pipeline

```sh
./pipe ingest sales examples/sales/csv_replay/sales.csv /tmp/example-sales.duckdb
./pipe ingest sales examples/sales/csv_replay/sales.csv /tmp/example-sales.duckdb
```

Query `daily_store_sales` for the published result. Each import retains the source filename and original bytes in `raw_deliveries`. Valid deliveries append typed rows to `raw_sales`. A repeated receipt counts once. Invalid CSV is retained and rejected. Conflicting facts for an existing key hold publication for investigation. This example uses store-scoped receipt IDs, integer USD cents and an explicit business date. Corrections need a new business decision.

## Start a local job

```sh
./pipe run sales
./pipe demo sales --request first-repair
./pipe status JOB
./pipe resume JOB
./pipe resume JOB --answer "Clarification consistent with the approved contract"
```

Launch returns immediately. Repeating a launch for the same request, budget and source revisions reuses its job. Resume restarts an interrupted worker; a job lock prevents competing workers. The default repair budget is two model turns. To retry a terminal blocked job after resolving its cause, launch with a fresh request name. Contract changes require a new approval and job.

For this slice, the model proposes replacement SQL for declared transformation modules through a structured response. It has no write tools in the coding session. The controller persists new content-addressed snapshots and invokes the pinned acceptance bundle in a separate local process. It checks the candidate hash and approved bundle before verification. The verifier receives only SQL and executes it with external file and network access disabled in DuckDB. This is local separation of roles under one OS account. It does not isolate against a process with unrestricted access to that account.

An accepted receipt identifies the exact candidate directory. The controller does not overwrite your working copy. Review the SQL at the receipt path before integrating it. The intake agent can read status and receipts on your behalf. SQLite job state, Codex logs, snapshots and receipts live under the user's Library/Application Support/pipeline-lab directory. PIPE_STATE_DIR overrides the base. A worker has a bounded verify timeout and a bounded coding-agent timeout. All acceptance databases are disposable. Normal ingest writes only the specified local database.

## Verification

The oracle compares independent keyed records and daily totals. Acceptance covers CSV replay, distinct receipts with identical amounts, store-scoped keys, out-of-order business dates, invalid amounts, conflicting records, and a real process kill before the DuckDB transaction commits. It queries the published table using a new connection after a failed publication, then retries. A randomized seed is included in the receipt. Replay the verifier's cases with `./pipe verify sales --seed NUMBER` against the same SQL. Unit tests also exercise forbidden reads, legal common-table expressions, known-bad transformations, launch idempotency, clarification and exhaustion. Controller unit tests use a stub agent. The demo uses the signed-in Codex CLI.

Source adapters for SQLite and Pub/Sub are later slices. The SQLite database used by this slice stores controller state; DuckDB stores sales. Use the repository explorer HTML to browse a snapshot of the source.

## Pipeline observability

Every CSV delivery emits ordered, timestamped JSON-readable events into a local SQLite sidecar, even when launched by a person or scheduler. The ingest command returns the delivery ID and journal path, including on ordinary failures. Stage events identify the source filename, SQL revision, raw retention, per-delivery and cumulative counts, expected and actual rows, elapsed milliseconds, and the first failed rule. Pipeline events omit CSV payloads. A delivery ID also identifies the retained source in DuckDB for local investigation.

```sh
./pipe runs sales --database /tmp/example-sales.duckdb
./pipe logs sales --database /tmp/example-sales.duckdb --run DELIVERY_ID
./pipe runs sales --job JOB --attempt 0
./pipe logs sales --job JOB --attempt 0 --run DELIVERY_ID
./pipe runs sales --journal /path/from/standalone/verify/output.sqlite
```

Runs lists the most recent 20 deliveries. Logs returns the ordered events for those runs or one selected run. A hard kill can leave a stage open. The last trace event alone cannot prove rollback. When given the original database, runs checks an atomic publication marker and distinguishes a committed result, an absent marker, and unavailable evidence. Acceptance uses disposable data databases and retains its journals with the local job. Each failed verification receipt links the trace and includes a structured stage failure when the failing delivery is known. The agent receives that diagnostic on its next repair turn. Set PIPE_TRACE_DB to an explicit local journal path for direct ingestion. If the journal is unavailable, ingestion prints a warning and continues. Earlier runs had no pipeline event journal.
