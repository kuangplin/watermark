# store_returns · trusted

Resolve source records to the product's agreed identity before handing them to refined. Output key: `store`, `return_id`, `line_no`.

## Test identity and corrections

In the contract cases, send two lines for the same return, correct just one, then resend the old revision. Write down the exact store totals before changing SQL. For a rejection, give the same line two different quantities with the same revision and source time. Expect trusted to fail `key_conflict` and retain the prior report. Compare the [revision policy tests](../../../../../tests/test_revision_policy.py).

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
| [checks.sql](checks.sql) | Find rows with missing required fields or duplicate keys. |
| [dag.py](dag.py) | Airflow entry point for this layer's scheduled or upstream-triggered task. |
| [ddl.sql](ddl.sql) | Create trusted_store_returns with the column types and nullability approved for this layer. |
| [layer.yaml](layer.yaml) | Layer configuration, including its input, output, schema and named quality checks. |
| [transform.sql](transform.sql) | Keep the latest revision of each return line, breaking revision ties by update time. |

<!-- /watermark:file-map -->
