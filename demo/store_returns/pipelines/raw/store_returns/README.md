# store_returns · raw

Capture a delivery and validate its source rows before handing it to trusted.

## Test a source obligation

Use the existing missing-quantity rejection as a template. Keep a passing baseline, send a new line with a missing required quantity, and expect the raw rule `schema_required_quantity`. Run verification and confirm the previous report survives. For a change to capture itself, exercise rollback, empty polls and retries against the [incremental capture tests](../../../../../tests/test_incremental_feed.py).

Edit the [approved examples](../../../contracts/store_returns/contract.yaml) and [layer definition](layer.yaml) together when the behavior changes. From the checkout root:

```sh
./pipe --workspace demo/store_returns check store_returns
./pipe --workspace demo/store_returns verify store_returns --seed 42
```

The first command checks the product files. The second exercises the entire contract on disposable data, including the downstream result.

<!-- watermark:file-map -->
## File map

| File | Purpose |
|---|---|
| [checks/.gitkeep](checks/.gitkeep) | Keeps the optional checks directory in a fresh checkout. |
| [checks.sql](checks.sql) | Find rows missing required source fields. |
| [dag.py](dag.py) | Airflow entry point for this layer's scheduled or upstream-triggered task. |
| [ddl.sql](ddl.sql) | Create raw_store_returns with the column types and nullability approved for this layer. |
| [layer.yaml](layer.yaml) | Layer configuration, including its input, output, schema and named quality checks. |
| [transform.sql](transform.sql) | Copy approved source fields into raw_store_returns in contract order. |

<!-- /watermark:file-map -->
