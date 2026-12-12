# Follow one reading through Watermark

**Why does north have two readings when both temperatures are 12?** Open the [three input rows](../demo/equipment/input.csv). The first two have different IDs, `r1` and `r2`. Each identifies a measurement. The [contract](../demo/equipment/contracts/equipment/contract.yaml) says that a repeated ID with identical values is a repeat observation. A different temperature for the same ID is a conflict.

This distinction is the reason for the three layers. A source can send a row twice. An analyst still wants to count that measurement once. Keeping the original rows lets us explain both numbers.

## See the answer change at each step

Run this block at the checkout root with the [Python dependencies installed](../README.md#build-and-use-the-equipment-example). The example uses the checked-in SQL. It needs no coding worker, Docker or scheduler. The subshell keeps the state directory and journal settings local to the example.

```sh
(
set -eu
work=$(mktemp -d)
echo "Inspect the results in $work"
export PIPE_STATE_DIR="$work/state"
unset PIPE_TRACE_DB
db="$work/readings.duckdb"
show_tables() {
    .venv/bin/python - "$db" <<'PY'
import sys
from adapters.duckdb_analytics import connect

with connect(sys.argv[1], read_only=True) as db:
    for layer in ("raw", "trusted", "refined"):
        rows = db.sql(f"SELECT * FROM {layer}_equipment ORDER BY 1, 3").fetchall()
        print(layer, rows)
PY
}

./pipe --workspace demo/equipment ingest equipment demo/equipment/input.csv "$db"
show_tables
./pipe --workspace demo/equipment ingest equipment demo/equipment/input.csv "$db"
show_tables

printf 'reading_id,site,temperature\nr1,north,99\n' > "$work/conflict.csv"
if ./pipe --workspace demo/equipment ingest equipment "$work/conflict.csv" "$db"; then
    echo "Expected a key conflict"
    exit 1
fi
show_tables
./pipe --workspace demo/equipment runs equipment --database "$db"
)
```

| Open the SQL | After the first file | After the same file arrives again | After the conflict |
|---|---|---|---|
| [Raw](../demo/equipment/pipelines/raw/equipment/transform.sql) copies each typed row | 3 observations | 6 observations | 7 observations, including the 99 |
| [Trusted](../demo/equipment/pipelines/trusted/equipment/transform.sql) keeps distinct facts | 3 readings | 3 readings | The check rejects the two versions of `r1`. The previous 3 rows remain. |
| [Refined](../demo/equipment/pipelines/refined/equipment/transform.sql) groups readings by site | north (2, 12), south (1, −1) | Same two rows | The stage never starts. North's peak stays 12. |

The last error is intentional. To inspect it, use the directory printed at the start and the **run** value printed with the error.

```sh
./pipe --workspace demo/equipment logs equipment --database /path/to/readings.duckdb --run RUN_ID
```

Look for `key_conflict` in trusted. Its measured value is one conflicting key, even though three observations share that ID. The two identical copies collapse first. SQL `DISTINCT` alone would still keep both temperatures. The runtime enforces the immutable key separately.

## Walk the code in execution order

1. **Pick the operation.** In [cli.py](../cli.py), start at `main` and jump to `ingest`. The workspace supplies the contract and SQL. The database argument chooses where the data lives. The journal path tells you where to look after a failure.
2. **Follow one delivery.** In [run_delivery](../harness/pipeline.py), read the three calls to `run_stage`. All three share the same delivery ID and revision. Only raw gets the source path. Pause here if you just want the order.
3. **Decide whether work is needed.** In [run_stage](../pipelines/common/product_runtime.py), `_bind` saves the original bytes and a copy of prior raw history on first capture. This commits before parsing. If a stage receipt already exists, the function returns it. Otherwise follow `_execute`.
4. **Follow the tables.** Use the table below to step through `_execute`. Each stage has its own transaction. A trusted failure rolls back trusted changes. Raw has already committed.
5. **Check the evidence.** [DeliveryTrace](../harness/telemetry.py) writes attempts to SQLite independently of DuckDB. A failed transaction can still leave useful logs. For publication, `runs --database` asks [reconcile_publication](../adapters/duckdb_analytics.py) to check the warehouse marker.

| Inside `_execute` | What to watch during trusted |
|---|---|
| `compile_stage_sql` | Validates the table definition, transform and check queries before the transaction. |
| `_prepare_destination` and `_open_predecessor` | A temporary view named `raw_equipment` points to **this delivery's** raw snapshot. A newer delivery cannot change what this query reads. |
| Transform and `_check_schema` | `_stage_result` holds the actual query output. Checking types here catches mistakes that a table insert might silently convert. |
| `_build_snapshot` → `_verify_trusted` | Checks for conflicts and compares the proposed facts with the expected facts. The third delivery stops here. |
| `_run_layer_checks` | A temporary view named `trusted_equipment` exposes the proposed snapshot to [checks.sql](../demo/equipment/pipelines/trusted/equipment/checks.sql). Each returned row is a violation. |
| `_publish` then `con.commit()` | The fully qualified destination selects the public table even while a temporary view has the same name. The update and stage receipt commit together. Refined also records the publication marker. |

## Why two similar runs can give different row counts

- **Same file, new delivery.** Each file-based `ingest` assigns a new delivery ID. Raw appends again. For a pipeline source, `ingest-upstream` uses the selected upstream run to identify the delivery. Selecting that same run again resumes it.
- **Same delivery, another attempt.** The product name and delivery ID determine the run ID. A retry has a new execution ID for logging. It reuses committed receipts and frozen input. A different release ID is rejected.
- **Old delivery finishes late.** Generation records capture order within a product. If a newer generation already committed the same downstream stage, the old attempt can finish without replacing its table. A late refined receipt says `superseded`. Raw still appends its own batch once.

Read [the runtime tests](../tests/test_product_runtime.py) beside the code. Start with `test_raw_replay_vs_new_delivery_and_conflict`, then `test_independent_delivery_snapshots_and_out_of_order_retries`. Predict which table changes before reading each assertion.

## Where did the SQL come from?

The example started with finished SQL. [Follow a repair](../controller/README.md#follow-a-repair) to see how a wrong peak of 13 gets caught. For a new product, the owner first approves examples and expected answers. The worker can propose trusted and refined SQL. The independent verifier judges it against those answers.

1. [start_build](../cli.py) registers the contract for `build` and starts a job. The separate `run` command starts a job for an existing registration and returns immediately.
2. [run in the controller](../controller/runner.py) reads the saved job state. Follow `verify` for a candidate and `edit` for a repair. A job ID follows this conversation across attempts. One attempt can exercise many deliveries.
3. [verify in the acceptance harness](../harness/acceptance.py) creates disposable trials. Follow `Trial.deliver` back to the same `run_delivery` you just read. `Trial.check_result` compares the resulting rows with the approved answers. The harness also exercises replay, failed publication and recovery.
4. [apply](../controller/runner.py) checks the acceptance receipt against the job, candidate and approved inputs and checks the workspace baseline before installation. A build receipt identifies the SQL that passed. A stage receipt identifies work committed for one delivery.

Local `ingest` runs the current workspace files and fingerprints them. It does not run acceptance or prove those files were installed by a build. For scheduled execution, follow [release selection](../pipelines/common/release.py) into the same `run_stage` one layer at a time.

The example above uses a fresh state directory with no build history. Expect `build_match` to be `unknown` even for a committed report. For an installed workspace, [compare a recorded delivery with the accepted product](operations.md#which-revision-ran) before assuming the SQL open in your editor produced those rows.

For the next change, use the [contract guide](contracts.md) for business meaning, [source guide](sources.md) for input formats, [architecture guide](architecture.md) for implementation boundaries or [operations guide](operations.md) for recovery.
