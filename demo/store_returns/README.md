# Hourly store returns

The demo store starts with Downtown returns 101 and 102, and Uptown return 101. Both Downtown returns contain a kettle. Downtown 101 also contains a toaster. Each row of the analyst report gives the total returned units for a store and product.

| Store | Product | Initial units |
|---|---|---:|
| Downtown | kettle | 2 |
| Downtown | toaster | 1 |
| Uptown | kettle | 1 |

The [contract](contracts/store_returns/contract.yaml) fixes the worked examples and expected rejections. The [manifest](pipelines/manifests/store_returns.yaml) points to each layer's schema, DAG, DDL, query and checks. The raw DAG runs at the start of each Eastern hour. Its captured range includes changes that accumulated during missed hours. A successful trusted commit triggers refined. The refined rule reconciles every reported group to the sum of its winning line quantities, including groups whose total is zero.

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
| [seed.py](seed.py) | Create the demo store database, preserving all subsequent operator edits. |
| [setup.py](setup.py) | Install the hourly store returns example and its writable SQLite source. |
| [source.sql](source.sql) | Creates the store source tables and transactional change feed. |
