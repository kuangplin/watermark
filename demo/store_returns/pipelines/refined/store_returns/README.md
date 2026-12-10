# store_returns · refined

Produce the analyst-facing result from the checked trusted snapshot. Output key: `store`, `product`.

## Test an analyst-facing rule

Add an approved case with two distinct returns for the same store and product. Compute the expected units by hand. For a custom quality rule, create a query under `checks/`, register its name and relative SQL path in `layer.yaml`, and make it return the violations. To prove reconciliation works, use a disposable candidate with a deliberately incorrect total and confirm the named rule fails. Restore the correct transform and rerun the same case. See the [named rejection tests](../../../../../tests/test_named_rejections.py).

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
| [checks/reconcile_returned_units.sql](checks/reconcile_returned_units.sql) | Reconcile published totals with current return lines, including missing store and product pairs. |
| [checks.sql](checks.sql) | Find rows with missing required fields or duplicate keys. |
| [dag.py](dag.py) | Airflow entry point for this layer's scheduled or upstream-triggered task. |
| [ddl.sql](ddl.sql) | Create refined_store_returns with the column types and nullability approved for this layer. |
| [layer.yaml](layer.yaml) | Layer configuration, including its input, output, schema and named quality checks. |
| [transform.sql](transform.sql) | Total the current returned quantities for each store and product. |

<!-- /watermark:file-map -->
