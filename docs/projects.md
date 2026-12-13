# Work with a Watermark project

For governed metric queries over a local publication, follow the [semantic product tutorial](semantic.md).

A pipeline is one folder. Describe the report, give examples with known answers and write two queries. Watermark generates the repetitive files, checks the answers and pins each delivery to a release.

## Get a report on your machine

From the Watermark checkout, [install the host tools](operations.md#1-set-up-a-clean-checkout) once. Put the checkout on your shell path, then move to an empty project directory. The commands below use a fresh temporary folder.

```sh
export PATH="$PWD:$PATH"
cd "$(mktemp -d)"
watermark init
watermark create sensors
watermark build sensors
watermark verify sensors
watermark deploy sensors
watermark run sensors
watermark verify sensors --env local
watermark status sensors
```

The CSV contains two different north readings of 12 and a south reading of −1. You should see two rows in `refined_sensors`. The north count is **2** because identity comes from the reading ID. Identical temperatures can belong to distinct readings. The run prints the DuckDB path. Query it locally with `SELECT * FROM refined_sensors ORDER BY site`.

Repeat with `watermark create store_returns` and replace `sensors` with `store_returns` in the subsequent commands. This example reads a SQLite outbox, resolves corrections, reconciles quantities with the producer and publishes three store/product groups. Look for **4 captured, 4 published, 4 confirmed**. The three numbers can diverge during a delivery or failure. A raw checkpoint alone says nothing about what an analyst can read.

`create` initializes a missing project automatically. Run the other commands from any directory inside the project. A new name starts from the equipment CSV unless you pass `--template store_returns` or use the exact name `store_returns`. Treat the scaffold as an example. Agree on the meaning and expected answers before replacing it with your own data.

## What you edit

```text
watermark.yaml                       project version, warehouse and byte limit
pipelines/sensors/
  README.md                          business notes and ownership details
  pipeline.yaml                      intent, identity, columns, input, schedule and stage options
  input.csv                          synthetic source for this example
  raw/checks/                        reject bad observations before appending
  trusted/transform.sql              retain one observation per identity
  trusted/checks/                    reject invalid facts
  refined/transform.sql              group facts into the report
  refined/checks/                    reject broken totals or grain
  tests/examples.yaml                deliveries and exact expected rows
  tests/rejections.yaml              baseline, invalid rows and the rule that must fail
```

The declaration uses [version 2 contract fields](contracts.md). Put the `cases` and `rejections` lists directly in the two test files. Use `[]` for no named rejections. The compiler reads the files by convention. An empty list of approved examples fails verification.

- For a synthetic DuckDB table, [profile and adopt an existing report](semantic.md#adopt-an-existing-warehouse). The input map `{duckdb: old.duckdb, table: feed}` resolves from the project root. It uses the CSV release encoding internally.
- A scalar `input` names a file relative to this folder, `outbox` for a live SQLite source or `watched` for a scheduled file. Use `source.kind` to choose CSV, TSV, SQLite or simulated Pub/Sub. [Source rules](sources.md) define identity and encoding.
- `stages` can set `schema`, `retry` and `sla` for each layer. Only raw can declare [outbox settings](sources.md#scheduled-incremental-sqlite-sources), `source_control` or `file_watch`. Each SQL filename under a layer's `checks/` supplies its rule name. The query returns violating rows. Zero rows pass.
- `watermark.yaml` accepts project version 1, `warehouse: duckdb` and a positive `max_input_bytes` (default 64 MiB). The limit covers fixed snapshots and the captured history read for replay. Live outbox and watched-file volume require separate operational limits.

Watermark writes generated files under `.watermark/build/NAME/REVISION/`. Open the path reported by `build` to see the canonical contract, layer metadata, DDL, DAGs and checks. Edit only the author folder. The generated tree uses the same format as [existing workspaces](architecture.md#layer-first-data-products). Keep the private `.watermark/` directory out of version control. It can contain actual input bytes, work history and reports.

## Add a business rule

Reject a blank site. First put the following list in `pipelines/sensors/tests/rejections.yaml`.

```yaml
- name: reject blank sites
  baseline: peak can arrive before cooler reading
  delivery: [[r6, "   ", 18]]
  stage: raw
  check: site_required
```

Run `watermark verify sensors`. It should fail because the check is missing. Add `pipelines/sensors/raw/checks/site_required.sql`.

```sql
-- Reject missing sites.
SELECT reading_id
FROM raw_sensors
WHERE TRIM(site) = '';
```

Verify again. The harness requires this specific check to reject the row and verifies that the previous report survives. A failure in a different check does not satisfy the example.

## Follow one change

```mermaid
sequenceDiagram
    actor Author
    participant Project as Project commands
    participant Harness as Independent verifier
    participant Catalog as Release catalog
    participant Runner as Local run or Airflow
    participant DB as DuckDB
    Author->>Project: build NAME
    Project->>Project: Expand one folder into a version 2 revision
    Author->>Project: verify NAME
    Project->>Harness: Exercise examples, rejections, replay and recovery
    Harness-->>Author: Receipt with lineage or the failing check
    Author->>Project: deploy NAME
    Project->>Harness: Recheck the exact captured package
    alt Verification or installation fails
        Project-->>Author: Leave the previous release active
    else Accepted
        Project->>Catalog: Retain package, install DAGs and activate
        Runner->>Catalog: Bind the raw run to one release
        Runner->>DB: Commit checked raw input
        Runner->>DB: Commit trusted facts from that raw snapshot
        Runner->>DB: Check and commit the refined report
        Runner->>DB: Read the published rows on a fresh connection
        Author->>Project: verify NAME --env local
        Project->>DB: Match the active package, receipt, marker and report
        Project-->>Author: Confirmed row count and release ID
    end
```

## Operate and recover

| Goal | Command and effect |
|---|---|
| Check SQL and inspect generated files | `watermark build NAME` runs static checks locally. `watermark verify NAME` runs the independent acceptance suite. |
| Ask a selected coding worker to repair SQL | `watermark build NAME --worker-command '["/absolute/path/to/worker"]'` uses the [worker protocol](worker.md) with a three-turn budget. A worker receives the approved examples and diagnostics. Answer a pending question by repeating the command with `--answer TEXT`. Only accepted downstream SQL is installed. A new request after a blocked or installed job starts fresh and retains previous job history. |
| Preview a release ID | `watermark deploy NAME --dry-run` computes the package ID and compares the schema with the active release. Activation performs the full verification and target checks. |
| Run once | `watermark run NAME` uses the active release. On the first local run it deploys if needed. After editing, deploy explicitly to switch releases. Use `--interval-end 2026-12-11T12:00:00+00:00` for a watched file. |
| Diagnose a failed run | `watermark status NAME` shows the active and visible revisions separately. `watermark logs NAME` shows recent events. Filter with `--run UUID` using the warehouse run from `latest.run` or `report.run` in status. The delivery token and raw run key serve different purposes. Use `--json` for full records. Piped output is JSON. |
| Retry the original delivery | `watermark run NAME --run-id RAW_RUN` uses the original assignment. Reuse the original interval if provided. You cannot assign one after the fact. Manual project deliveries do not count toward scheduled deadlines. A fresh raw run selects the current release. |
| Undo a release | `watermark rollback NAME` rechecks and reactivates the previous distinct release. Existing runs stay pinned. The report changes on the next successful publication. Rollback keeps warehouse history and checkpoints. |
| Reproduce historical results | `watermark backfill NAME --from 1 --to 3` rebuilds committed raw history through generation 3 and evaluates the requested inclusive range with each original release. Read the separate DuckDB file in `backfills/`. No live cursor or report moves. A missing generation in the requested range, damaged capture or mismatch with the original raw snapshot stops replay. |
| Schedule the environment | With the local Watermark image available, `watermark serve` runs Airflow and Console in the foreground. [Setup](setup.md) explains the ports and boundaries. Stop with Ctrl-C. |

Use `./pipe --workspace DIR ingest-upstream` for an explicitly selected upstream snapshot in a version 2 workspace. The project scheduler rejects implicit upstream selection. [The application boundaries](architecture.md#python-dependency-boundaries) explain how to add a reader or change the warehouse implementation.

### When an older report remains visible

`status --json` shows `generation` for the latest bound capture and `report_generation` for the last publication. A failed capture can leave the first ahead of the second. Even if they agree, a late retry can append raw rows after the report froze its input. Read `report_error` in both cases. Resolve the source problem, run a fresh delivery and recheck the environment before promoting. [Follow the failure sequence](architecture.md#what-happens-on-retry).

## Promote an exact release

`local`, `staging` and `production` are separate directories under `.watermark/` on this machine. Each holds its own releases, warehouse, source state and history. They share the same operating-system account. Use only synthetic data in this rehearsal. The production flag exercises policy locally. A digest confirms the operator's selection and provides no independent identity check.

1. Specify an owner, criticality, a delivery SLA and reviewed non-PII classifications on every input and output column. Review the definitions against the actual data.
2. Provision each target's live SQLite outbox at `.watermark/ENV/sources/NAME.sqlite`, or deliver watched files into `.watermark/ENV/inbox/NAME/`. Only the local returns example seeds sample data. Fixed inputs are packaged byte for byte and travel with their release.
3. Run `watermark deploy NAME --env staging`, then `watermark run NAME --env staging`. Inspect the result with `watermark verify NAME --env staging`. Record the full SHA-256.
4. Use `watermark deploy NAME --env production --approve SHA256`. The candidate must match the active, readable staging report. An open deadline incident blocks promotion. Run or schedule production and verify it with `--env production`.
5. For production rollback, confirm the previous release in staging again and pass its ID to `rollback` with the same environment and approval options. Incompatible schema, key, correction or source changes require an explicit migration or a new product.

For a managed deployment, independently provision authentication, access controls, retention, backups, budgets, alert routing and an actual target-engine verifier. [BigQuery](architecture.md#bigquery-deployment-target) remains a separate integration.
