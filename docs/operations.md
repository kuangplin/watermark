# Operating a local pipeline

If your folder contains `watermark.yaml`, use the [project runbook](projects.md#operate-and-recover). It covers target verification, diagnosis, retry, promotion, rollback and backfill. The host dependencies below work for both command surfaces.

A build installs SQL in a workspace. An ingestion verifies a frozen copy of the product before using it to write a named input to DuckDB. Keep the workspace path, pipeline name and target database together. Keep the job ID for a build and the delivery ID for an import. They refer to different events.

## 1. Set up a clean checkout

Run the following from the repository root with a POSIX shell and Python 3 with venv support. The controller uses POSIX file locks. The local launcher selects the checkout's own `.venv/bin/python`.

Use a Python interpreter compatible with the pinned DuckDB package. The tested Mac setup uses Python 3.9.6 for the factory. If the terminal defaults to Python 3.15, use `/usr/bin/python3 -m venv .venv` on this Mac for the first line below. DuckDB 1.3.2 has no prebuilt Python 3.15 wheel for Apple Silicon.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
./pipe --help
work=$(mktemp -d)
./pipe --workspace "$work" list
./pipe --workspace "$work" check
```

A fresh `list` returns `{"pipelines":[]}`. A passing `check` returns `passed: true`, an empty diagnostics list and the pipelines it checked. At this point it can check the factory's Python and architecture rules. A registered pipeline adds its model checks. For the full suite, install the [development dependencies and run the regression checks](verification.md#set-up-the-development-checks). The test suite exercises the worker protocol with test doubles and local commands and runs the local verifier. For a live coding run, make the configured worker available to the same user and environment that will launch the controller.

For the default worker, check `command -v codex` and `codex login status`. It runs a read-only Codex session and submits the contract, its example data, candidate SQL, verifier details and any clarification to the configured model service. To select a different executable, use the [worker protocol](worker.md). Local ingestion and verification run without a model call.

Use a persistent workspace for regular work. Omitting `--workspace` selects the factory's installation directory. Relative input, contract and database paths in the examples resolve from the shell's current directory. Pass `--workspace DIR` **before** the subcommand.

## 2. Register, build and apply

First agree on the source grain, identity key and correction policy, the output grain and units, and expected values for representative inputs. Keep examples that distinguish two plausible interpretations. The equipment fixture is a complete worked contract. For your own source, use the [contract guide](contracts.md) and [source conventions](sources.md).

```sh
./pipe --workspace "$work" build equipment --contract demo/equipment/contracts/equipment/contract.yaml
```

This registers the contract, checks factory Python, launches or reuses a job, waits, then applies an accepted candidate. On success, keep the `job` and `pipeline` identifiers. A build can also exit with a pending question or a blocked job. The emitting terminal prints the job ID to standard error when it starts waiting. Keep standard output available for the JSON result.

| Field in a successful `build` or `apply` | What it tells you |
|---|---|
| `worker_turns` | Turns reserved over the life of this job. Zero means the initial SQL passed. A question or interrupted call can consume a turn. |
| `installed` | Every accepted SQL path present after application, including files that already matched. |
| `changed` | SQL paths written by this application. Applying the same installed job again returns an empty list even when the original job used a worker. |

For example, a build with two installed paths, zero turns and no changes verified the existing SQL. It gives no evidence about who originally wrote those files. [Follow a repair through the controller](../controller/README.md#follow-a-repair).

To control the apply boundary, use this sequence in a fresh workspace or with an already registered, matching contract.

```sh
./pipe --workspace "$work" create equipment --contract demo/equipment/contracts/equipment/contract.yaml
./pipe --workspace "$work" run equipment --budget 3 --request first-approved-build
```

Record the returned `id` in a shell variable named `job`. `run` returns while the detached controller works. Use `./pipe --workspace "$work" status "$job"` to read the current row. After acceptance, run `./pipe --workspace "$work" apply "$job"`. Use the same apply command after an accepted job resumed from a paused blocking build.

| Status | Meaning | Action |
|---|---|---|
| `verifying` | The independent local process checks the current SQL snapshot. Attempt zero checks what existed at launch, which may be empty. | Wait for the result or inspect the attempt's receipt when available. |
| `editing` | The candidate failed a check and the configured worker has a bounded turn to propose SQL. | Read `attempts`, `budget` and `detail` for context. |
| `needs_input` | The worker returned an owner question. | For clarification within the approved meaning, use `resume JOB --answer 'owner answer'`. |
| `blocked` | The error, exhausted budget or out-of-scope condition is in `detail`. | Fix the cause, then use a fresh request label for a new job. |
| `accepted` | A passing receipt matches the job's candidate. `installed` indicates whether it has been applied. | Apply if needed and inspect the returned file list. |

The default budget is three model turns. Accepted values are one through five. Verification of the starting SQL consumes zero model turns. The job records a turn before invoking the worker, so an interrupted call can consume a turn. Repeating a launch with the same workspace, pipeline, request label, budget, approved bundle, candidate and worker selection reuses the job. After fixing a terminal failure, try a new label such as `--request repaired-worker-path`. A registered name accepts the same contract again. For revised business meaning, approve a revised contract and build it under a new pipeline ID or in a new workspace. A fresh target database makes the new contract's history explicit.

## 3. Run a delivery and read the refined table

After a successful build, this sequence imports the example file and queries the analyst-facing output. Each accepted input row has a stable `reading_id`. Replaying the file adds another landed delivery and raw rows. The trusted count and per-site output remain the same.

```sh
db="$work/equipment.duckdb"
./pipe --workspace "$work" ingest equipment demo/equipment/input.csv "$db"
.venv/bin/python - "$db" <<'PY'
import sys
from adapters.duckdb_analytics import connect

with connect(sys.argv[1], read_only=True) as con:
    print(con.sql("SELECT site, reading_count, peak_temp FROM refined_equipment ORDER BY site").fetchall())
PY
```

Expected output is `[('north', 2, 12), ('south', 1, -1)]`. Ingestion returns the pipeline, a delivery UUID named `run`, and a journal path. An ordinary failed import returns an error and the evidence paths/IDs available for that import. The target database's parent directory must exist and be writable. Raw payloads may contain source data that needs the same access restrictions as the original files.

Both `ingest` and `ingest-upstream` freeze the workspace files, run independent acceptance in a private process and deliver only the tested copy. The extra verification takes time on each local invocation. A failure before ingestion returns no run ID and leaves the target untouched. Use `verify NAME --seed 42` for detailed diagnostics. A successful ingestion returns `verified_revision`. A build receipt remains the separate record of an authorized installation. Scheduled deliveries reuse their verified package.

When the contract reads another product, use the upstream run UUID reported by `runs` or the stage receipt:

```sh
./pipe --workspace WORKSPACE ingest-upstream DOWNSTREAM DB --upstream-run RUN_UUID
./pipe --workspace WORKSPACE runs DOWNSTREAM --database DB
```

A selected trusted layer must have committed; a selected refined layer must have published. The downstream journal records the selected upstream identity. Repeating the same command resumes the same pinned delivery. See [upstream layer contracts](contracts.md#consume-an-upstream-layer) for scope and correction semantics.

## 4. Locate files and set permissions

| Location | Contents and access |
|---|---|
| Installation checkout | `pipe`, `cli.py`, Python packages, pinned package requirements, skills and optional fixtures. The operator needs read and execute access. Installing dependencies writes the checkout's virtual environment. |
| Workspace | `contracts/NAME/contract.yaml` and installed `pipelines/{raw,trusted,refined}/NAME/` files. Registration and application need write access. |
| Controller state | By default, `~/Library/Application Support/watermark/<workspace-hash>/`. Existing workspaces can continue using their previous state directory, preserving jobs and locks. The 16-character hash is derived from the resolved workspace path. This directory holds `jobs.sqlite`, locks, standalone verification journals and per-job directories. |
| Job directory | `approved/` holds the pinned bundle. `snapshots/<candidate-hash>/` holds revisions. `receipt-N.json`, `pipeline-N.sqlite`, `controller.log` and, for coding turns, `agent.log` carry the evidence for attempt N or the job. A journal appears when an attempt emits a delivery event. |
| Target and trace | The DuckDB file supplied to `ingest` holds source payloads, raw data, derived tables and publication markers. Its default trace is the separate SQLite file `<target>.runs.sqlite`. Both need a writable location. |

To choose a state base for a new set of jobs, set `PIPE_STATE_DIR` before launching, and use that same setting for status, resume and apply. To direct ingestion traces to an explicit file, set `PIPE_TRACE_DB` and ensure its parent directory exists. That setting also overrides the default standalone verification journal. A controller verification attempt selects its own journal. Use the path returned by the command to inspect the right file. The program expects a single trusted OS account, accessible local files and a trusted worker executable. A command worker inherits the invoking account's permissions. Controller state, worker logs and landed payloads warrant restricted local storage.

For an existing job, its status gives the workspace and current candidate hash. A completed verifier receipt includes the snapshot path and the attempt's journal path. The following prints the state directory for a workspace using the same setting as the CLI.

```sh
.venv/bin/python - "$work" <<'PY'
from pathlib import Path
import sys
from controller.jobs import directory

print(directory(Path(sys.argv[1])))
PY
```

## 5. Investigate an unexpected result

In the console, select an Airflow run in the embedded UI or Run history to pin its delivery in Activity logs. Open a stage to see its attempts in journal order. A failed attempt shows the recorded quality rule and the expected and observed values when available. **DAG task logs** shows the local log for the selected stage attempt and its sibling tasks, including downstream triggers. Use **Load more** for long logs or **Open in Airflow** for the native task view. A stage with no completion record may still be running or may have been interrupted. Use the delivery publication status to establish whether refined committed. **All events** exposes the underlying journal. Older deliveries may lack Airflow attempt identifiers. Use the delivery selector to return to **Follow latest delivery**.

Start from the route that produced the result. `runs` summarizes the most recent 20 matching deliveries. `logs` returns their ordered stage events. Pass a known `--run` to select that specific delivery, including one older than the last twenty. Replace the capitalized placeholders below with values from command output.

| Question | Commands after `./pipe --workspace "$work"` | What to inspect |
|---|---|---|
| Why did my input fail? | `runs equipment --database "$db"`, then `logs equipment --database "$db" --run RUN` | Find `stage_failed` and its rule, source row, field and counts when available. |
| Did an interrupted publish commit? | `runs equipment --database "$db" --run RUN` | A matching DuckDB transaction marker confirms the commit. `unconfirmed` can carry evidence that no marker was observed, or that the file could not be inspected. |
| Which approved case failed? | `verify equipment --seed SEED`, then `runs equipment --journal JOURNAL` and `logs equipment --journal JOURNAL --run RUN` | Check the named scenario, expected and actual result and any SQL diagnostics. Some passing scenarios intentionally produce failed deliveries. |
| What happened during a build? | `status JOB`, then `runs equipment --job JOB --attempt N` and `logs equipment --job JOB --attempt N --run RUN` | Read that attempt's receipt. Missing SQL and static violations can fail before a single input is delivered. Without `--attempt`, the job route chooses the most recent existing attempt journal. |

Suppose two deliveries each contain the same three equipment readings. On the second, **3 received · 6 total** means three rows in this file and six in this delivery’s raw snapshot. Trusted should report three distinct rows. Refined should contain two sites. If north has the wrong peak on a valid delivery, compare the refined SQL to the measure in the contract and run a case with the higher reading first. Counts alone cannot catch a minimum substituted for a maximum.

A failed raw validation leaves the captured payload available if landing succeeded. Correct the input and submit a new delivery. If the rule is `key_conflict`, both typed versions already exist in raw history. Retrying the same input keeps the conflict present and holds later publications for that pipeline. Establish the authoritative facts with the owner, preserve the affected database, and validate a replay of the approved input history into a fresh target. Changing the immutable-key rule requires a revised contract. For output-schema, trusted-identity or layer-check failures, use the observed stage and candidate revision to reproduce the defect and verify the revised SQL.

**Did the report change?** Check the original DuckDB database. A matching entry in `pipeline_publications` proves a commit even if logging stopped early. Without a marker, a recorded failure means `not_committed`. An interrupted run or unreadable database leaves publication `unconfirmed`. Journal-only commands cannot check the warehouse.

### Which revision ran?

In **Activity logs**, expand the build or release below **Refined**. A matching receipt shows the inputs to each output column. **Rows depend on** lists fields used to select or group rows. Open **All events** for IDs and fingerprints.

For the same comparison in the original workspace, run `./pipe --workspace DIR runs NAME --database DB --run RUN`.

| `build_match` | Meaning |
|---|---|
| `matched` | The revision matches an installed build. Inspect it with `status JOB` using `build_job`. |
| `different` | None of the comparable builds match. Even a SQL comment can change the revision. |
| `unknown` | No comparable history is available, for example with older receipts or journal-only inspection. |
| `scheduled` | `release_id` identifies the original package. Its receipt supplies the column map when available. |

The first completed stage establishes the ID. If no stage completed, check individual attempts. A later failed retry cannot overwrite the ID. A build installed later can match the same files, so a match alone cannot identify who ran them or which data they used.

For **current** files, run `./pipe --workspace DIR lineage PRODUCT`. Add `--with-upstreams` to trace linked products. Unresolved dependencies appear as unknown.

## 6. Recover a build

- **Terminal closed or controller stopped.** Look up `status JOB` using the original workspace and state base. For an active job run `resume JOB`. The worker lock allows one worker to advance the state. A blocking `build` also checks for a stopped controller and makes bounded restart attempts.
- **Question or exhausted budget.** Answer a pending question with `resume JOB --answer TEXT`. For a blocked job, inspect `detail`, the last receipt and worker log. A corrected executable, additional allowed budget or approved new scope belongs to a new launch.
- **Install interrupted.** An operation can report a pending install and name its job. Run `./pipe --workspace "$work" apply JOB` with that exact ID. Under the workspace lock, the installer reconciles partial files against its snapshot and baseline, then rechecks eligibility. Preserve the job directory and marker for this recovery.
- **Workspace changed during build.** Apply checks the pinned application and contract, candidate hash, receipt and launch baseline. If another edit has changed the target, inspect both revisions and launch a fresh job from the intended baseline. An already installed, matching revision can be applied again.
- **Unknown job or denied access.** Verify the resolved workspace path, user account and `PIPE_STATE_DIR`. Check access to the state directory, input file, database and journal parent, and disk space. Moving a workspace changes the default state lookup. An old job without a recorded install baseline needs a new build.
- **Worker failed to start.** Check the executable from the launching account and read `agent.log` and `controller.log` when present. For a command worker, verify executable permission and absolute script paths. The worker's current directory is inside the job. Confirm the command returns the expected JSON protocol before launching a fresh request.

## Read an incremental report status

Run `./pipe feed-status store_returns --database PATH` or open Activity logs for the product. These fields describe the latest observed feed. A past delivery retains its own receipt.

| Field | Meaning |
|---|---|
| `checkpoint`, `backlog` | Raw acknowledged cursor and remaining changes at the last poll. Zero backlog alone proves no report delivery. |
| `published_checkpoint` | Source cursor on the newest marked refined version. |
| `confirmed_checkpoint`, `confirmed_at` | Cursor and first successful warehouse read for that version. Missing evidence stays null. |
| `report_status` | `pending` while the latest poll awaits a matching confirmed version, `confirmed` when it matches, `source_error` after a failed poll, or `unavailable` if warehouse evidence is inaccessible. |
| `capture_to_read_seconds` | Time from observation of the published batch to first confirmed read. |
| `oldest_change_to_read_seconds` | Time from the oldest outbox insertion in that published batch. Empty batches and bootstrap snapshots have no such clock. |

Check `last_successful_poll` before relying on the result. A confirmed version can age while the scheduler is stopped. Read the [pilot recovery steps](../demo/store_returns/README.md#recover-a-delivery) before clearing a failed interval.

## Operating limits

Watermark accepts bounded deliveries with an immutable-key policy or an ordered per-key correction policy. Each delivery is captured in memory and the derived tables are rebuilt from accumulated raw history. SQLite sources can use complete snapshots or a transactional outbox inspected with `./pipe feed-status NAME --database PATH`. Raw freezes each incremental batch before loading and acknowledges its cursor after the warehouse commit. An expired cursor stops capture for an explicit recovery decision. Simulated Pub/Sub uses local input files. Capacity planning for a particular history size, broker acknowledgment, multi-host scheduling and schema migrations require additional work. The [architecture](architecture.md) describes where each extension belongs. For the exact receipt checks and their coverage, read [verification](verification.md).

<!-- watermark:interface:start -->
## Pipe command reference

| Command | Arguments |
|---|---|
| `(global)` | `--workspace` (default factory directory, Path) |
| `apply` | `job` (required) |
| `build` | `name` (required)<br>`--contract` (required, Path)<br>`--budget` (choices 1, 2, 3, 4, 5, default 3, int)<br>`--request` (default approved-contract)<br>`--worker-command` (JSON_ARGV) |
| `check` | `name` |
| `create` | `name` (required)<br>`--contract` (required, Path) |
| `feed-status` | `name` (required)<br>`--database` (required, Path) |
| `ingest` | `name` (required)<br>`input` (required, Path)<br>`database` (required, Path) |
| `ingest-upstream` | `name` (required)<br>`database` (required, Path)<br>`--upstream-run` (required) |
| `lineage` | `name` (required)<br>`--with-upstreams` (default False) |
| `list` | `--metadata` (default False) |
| `logs` | `name` (required)<br>`--database` (Path)<br>`--journal` (Path)<br>`--job`<br>`--attempt` (int)<br>`--run`<br>Choose one of --database, --journal, --job |
| `resume` | `job` (required)<br>`--answer` |
| `run` | `name` (required)<br>`--budget` (choices 1, 2, 3, 4, 5, default 3, int)<br>`--request` (default approved-contract)<br>`--worker-command` (JSON_ARGV) |
| `runs` | `name` (required)<br>`--database` (Path)<br>`--journal` (Path)<br>`--job`<br>`--attempt` (int)<br>`--run`<br>Choose one of --database, --journal, --job |
| `status` | `job` (required) |
| `verify` | `name` (required)<br>`--seed` (int) |
<!-- watermark:interface:end -->
