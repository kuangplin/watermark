# Hourly store returns

The demo store starts with Downtown returns 101 and 102, and Uptown return 101. Both Downtown returns contain a kettle. Downtown 101 also contains a toaster. Each row of the analyst report gives the total returned units for a store and product.

| Store | Product | Initial units |
|---|---|---:|
| Downtown | kettle | 2 |
| Downtown | toaster | 1 |
| Uptown | kettle | 1 |

The [contract](contracts/store_returns/contract.yaml) fixes the worked examples and expected rejections. The [manifest](pipelines/manifests/store_returns.yaml) points to each layer's schema, DAG, DDL, query and checks. The raw DAG runs at the start of each Eastern hour. Its captured range includes changes that accumulated during missed hours. A successful trusted commit triggers refined. The refined rule reconciles every reported group to the sum of its winning line quantities, including groups whose total is zero.

## Follow one return from source to reader

Run the [readiness tests](../../tests/test_report_readiness.py) from the checkout root. They create temporary databases and call the same stage functions that Airflow invokes. They do not require a container or a worker account.

```sh
.venv/bin/python -m unittest tests.test_report_readiness -v
```

Start with `test_capture_is_distinct_from_publication_and_readback`. Downtown initially has two kettles. A correction adds five. Immediately after raw, the feed has no backlog, yet the last confirmed report still has two units.

| Point in the exercise | Captured cursor | Published cursor | Confirmed cursor | Report |
|---|---:|---:|---:|---|
| Initial delivery | 4 | 4 | 4 | 2 kettles |
| Correction captured | 5 | 4 | 4 | Last version still has 2. The restricted reader waits. |
| New version confirmed | 5 | 5 | 5 | 7 kettles |

The same cursor can occur on several polls. The delivery and release IDs must match too. A later poll with no new changes still checks all store totals. An older attempt that finishes last keeps its own `superseded` outcome. It cannot claim the later delivery's read time.

```mermaid
sequenceDiagram
    participant S as Store database
    participant R as Raw
    participant T as Trusted
    participant F as Refined
    participant W as Warehouse
    participant C as Read-only probe
    participant M as Deadline monitor
    R->>S: Read changes and current store totals in one transaction
    S-->>R: Cursor range and independent totals
    R->>W: Commit checked batch and source evidence
    R->>T: Pass the frozen delivery ID
    T->>F: Pass the checked winning lines
    F->>F: Compare candidate to trusted and to source totals
    alt Missing or divergent data
        F-->>M: No product confirmation
    else Newer version already won
        F-->>M: Stage complete only
    else Checks pass
        F->>W: Atomically commit table, receipt and publication marker
        C->>W: Read the same run and compare all rows with its snapshot
        C-->>M: Record first successful read for this exact interval
    end
```

**What determines trust.** [Seed](seed.py) installs a producer view named `return_totals`. It aggregates current `return_lines` independently of the change log. [Raw configuration](pipelines/raw/store_returns/layer.yaml) requires both seeded stores in this view. Extra stores are allowed and included. A missing required store stops capture. An omitted outbox edit fails `source_reconciliation` before the candidate can replace the visible version. The comparison covers the complete output including duplicates, cancellations and zero totals. The producer still owns source correctness. This check cannot detect an error shared by the source of truth and the outbox.

**What determines timeliness.** The demo polls hourly and sets a 900-second product deadline after the hour. A change just after a poll can wait nearly an hour before capture. The outbox records insertion time inside the producer transaction. Capture time records when Watermark observed the batch. The first read time records a separate read of the committed DuckDB version. A BI cache, the optional HTTP reader and a true source commit clock each need their own instrumentation for stronger promises.

## Try the restricted reader

The following uses a private, disposable local directory. Run from the checkout root. The three calls run a real delivery against the demo source without Airflow.

```sh
work=$(mktemp -d)
export WATERMARK_DATA="$work"
.venv/bin/python -m demo.store_returns.setup
.venv/bin/python - <<'PY'
import os
from pathlib import Path
from pipelines.common.release import run_product

data = Path(os.environ["WATERMARK_DATA"])
token = run_product(data, "store_returns", "raw", "demo-1", 1)
for stage in ("trusted", "refined"):
    run_product(data, "store_returns", stage, "watermark__" + token["delivery"], 1, token)
PY
./pipe feed-status store_returns --database "$work/products/warehouse.duckdb"
export WATERMARK_RETURNS_TOKEN="$(openssl rand -hex 32)"
.venv/bin/python -m demo.store_returns.report "$work" &
reader=$!
```

In the same shell, the first request should return HTTP 401. The second should show the three seeded rows with their confirmed cutoff. The token stays out of curl's command arguments.

```sh
curl -i http://127.0.0.1:58176/returns
printf 'Authorization: Bearer %s\n' "$WATERMARK_RETURNS_TOKEN" |
    curl -fsS -H @- http://127.0.0.1:58176/returns
kill "$reader"
unset WATERMARK_RETURNS_TOKEN WATERMARK_DATA
```

[The reader](report.py) serves one route on loopback. It checks the active release, matching publication, explicit non-PII classifications and independent totals on every read. It withholds results while a new delivery is pending, after a source error, after 75 minutes without a fresh confirmed poll, or when evidence is missing. HTTP 503 means the caller must wait or contact the product owner. The operator can still inspect the last table. Stop the listener to revoke its local token.

This example assumes one trusted operating-system account. The token protects this listener only. Anyone with access to the operator console, local Airflow admin port or database files has other routes to data. Keep them private. A shared deployment needs separate identities, encrypted transport, protected credentials, audit records, enforced storage permissions and a reader with read-only grants.

## Recover a delivery

- **Source error.** Restore the store inventory or producer view before retrying raw. Investigate an expired retention floor with the source owner.
- **Reconciliation failed.** Inspect the current store lines and change feed at the captured cutoff. Repair missing source changes with an authoritative revision, then run a new delivery. The prior delivery remains bound to its original evidence.
- **Publication committed, confirmation missing.** Retry refined with the original token. The task reuses the committed result and attempts a fresh read. A newer visible version cannot confirm the original interval.
- **A correction conflicts with an existing key.** Preserve the database and journals. Rebuild and verify in a separate target after resolving the conflicting records with the owner. Never advance a cursor manually to clear an incident.

Existing deployments keep their pinned package on restart. For a rehearsal use a fresh instance. To adopt this policy on an existing installation, preserve the current release and source, run `demo.store_returns.seed` against the existing source to install the view, verify the required stores, then promote the reviewed package through the [release mechanism](../../pipelines/common/release.py). Restart long-lived monitor and console processes on the same code revision. Historical receipts without a probe cannot establish a confirmed read.

## PII classification

The contract describes and classifies all seven input columns and three refined columns. The demo uses synthetic stores, returns, and timestamps and provides no customer or receipt lookup. Its contract reports `contains_pii: false` through `./pipe --workspace demo/store_returns list --metadata`. That classification is for this demo only. Review the return key, precise timestamps and small-group results before adopting the contract with real records.

## Exercise the store writer

For a disposable standalone source, run the following from the checkout. Seed creates the source once. Repeating it preserves edits and the outbox. For the scheduled demo, the same source lives at `$WATERMARK_DATA/sources/store_returns.sqlite` inside the Airflow environment.

```sh
work=$(mktemp -d)
.venv/bin/python -m demo.store_returns.seed "$work/store.sqlite"
sqlite3 "$work/store.sqlite" <<'SQL'
PRAGMA foreign_keys = ON;
BEGIN;
UPDATE return_lines SET quantity=2, revision=2, updated_at=1796896800000000
 WHERE store='Downtown' AND return_id=101 AND line_no=1;
UPDATE return_lines SET quantity=3, revision=2, updated_at=1796897100000000
 WHERE store='Downtown' AND return_id=101 AND line_no=1;
COMMIT;
SELECT change_id, store, return_id, line_no, quantity, revision, updated_at
 FROM return_changes ORDER BY change_id;
SQL
```

The two edits produce change IDs 5 and 6. An hourly poll spanning both IDs captures both postimages. Downtown kettle units become four, including the unit on return 102. The toaster sibling remains at one. Set that toaster's quantity to zero at revision 2 to cancel it. Its group remains visible with zero units. Omitting the toaster from subsequent batches preserves its current value.

## Source obligations and recovery

The [schema](source.sql) gives each store-scoped return a header and each line a stable number within the return. The store application uses ordinary INSERT and UPDATE statements on return lines with SQLite foreign keys enabled. Triggers write complete change rows in that same transaction. ROLLBACK restores both tables. Line deletion and identity changes are rejected. A late lower-ranked update appends its observation and preserves the current winner for bootstrap. Source update time uses Unix UTC microseconds. The outbox's UTC capture time serves backlog age measurements independently of business ordering.

Only the source owner expires log entries. For example, after deciding consumers can discard all changes through ID 4, execute `UPDATE return_feed_state SET retention_floor=4 WHERE singleton=1`. The statement advances the lowest resumable cursor and deletes the corresponding prefix atomically. Keep the authoritative current rows and the change log in the same SQLite database. For a new consumer without complete history, bootstrap reads current lines with the matching upper cursor from one consistent snapshot. An existing consumer behind the floor needs reconciliation. Resolve any disputed equal-ranked source edits against the authoritative store records before re-establishing a baseline.

Validate the checked-in product with `./pipe --workspace demo/store_returns check store_returns` and `./pipe --workspace demo/store_returns verify store_returns --seed 42`. The scheduled path binds each source batch before decoding and reuses the bound batch on retry. To inspect the committed result, query `SELECT store, product, total_units FROM refined_store_returns ORDER BY store, product` in the product warehouse.

## Directory map

| Entry | Purpose |
|---|---|
| [contracts/](contracts/) | Approved product behavior and acceptance cases. |
| [pipelines/](pipelines/) | Layer definitions and shared code for running data products. |
| [check_schedule.py](check_schedule.py) | Trace an hourly store returns poll through Airflow and its warehouse publication. |
| [report.py](report.py) | Serve confirmed, reconciled returns through a restricted local reader. |
| [seed.py](seed.py) | Create the demo store database, preserving all subsequent operator edits. |
| [setup.py](setup.py) | Install the hourly store returns example and its writable SQLite source. |
| [source.sql](source.sql) | Creates the store source tables and transactional change feed. |
