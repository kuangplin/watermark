# Shared pipeline code

Follow a scheduled delivery from [DAG construction](product_dags.py) to [release and input binding](release.py), then [layer execution](product_runtime.py). For an incremental SQLite source, raw capture passes through [the checkpoint reader](incremental.py).

[Follow one equipment reading](../../docs/walkthrough.md) through the Python calls, SQL tables and logs.

## Run tests from the checkout root

| What to exercise | Command | Entry point |
|---|---|---|
| All Python framework tests | `.venv/bin/python -m unittest discover -s tests -v` | Python's unittest discovery loads [the test modules](../../tests/README.md). |
| Quality checks on real layer transactions | `.venv/bin/python -m unittest discover -s tests -p test_layer_quality_rules.py -v` | [Layer quality tests](../../tests/test_layer_quality_rules.py) exercise multiple named rules, violations and replay. |
| Store returns against its approved examples | `./pipe --workspace demo/store_returns verify store_returns --seed 42` | [CLI](../../cli.py) calls the [acceptance harness](../../harness/acceptance.py) function `verify()`. A build also invokes it through the [independent verifier](../../controller/verifier.py). |

## What runs a data quality check during delivery?

1. In a scheduled run, the task built by [`make_dag()`](product_dags.py) launches [`run_product()`](release.py) for one layer. Local ingestion enters through [`run_delivery()`](../../harness/pipeline.py). Both reach [`run_stage()`](product_runtime.py).
2. Before the layer transaction, `compile_stage_sql()` reads the schema, the base `checks.sql` and the named `custom_checks` in the layer YAML. `_execute()` runs the transform and checks the proposed output.
3. In `_run_layer_checks()`, find **`for label, query in checks`**. DuckDB counts the rows returned by each rule, starting with the base check. Zero passes. A violation records the rule and count, raises a quality error, and rolls back the layer. A successful layer commits after the checks pass.

For a worked example, compare the [returns layer configuration](../../demo/store_returns/pipelines/refined/store_returns/layer.yaml), [base field and key checks](../../demo/store_returns/pipelines/refined/store_returns/checks.sql), and [returned-unit reconciliation](../../demo/store_returns/pipelines/refined/store_returns/checks/reconcile_returned_units.sql).

## Directory map

| Entry | Purpose |
|---|---|
| [source_formats.py](source_formats.py) | Reviewed delimited formats and watched file suffixes. |
| [airflow_state.py](airflow_state.py) | Read scheduler history and follow exact product DAG runs in standalone Airflow. |
| [completion.py](completion.py) | Persist first scheduled stage completion times independently of deadline reconciliation. |
| [errors.py](errors.py) | Errors raised by product quality checks. |
| [file_map.py](file_map.py) | Build linked authoring guides for the raw, trusted and refined product directories. |
| [file_watch.py](file_watch.py) | Freeze the first observed final file and record durable per-interval cutoff decisions. |
| [health.py](health.py) | Resolve the active deployment and the report readers can see. |
| [incremental.py](incremental.py) | Pull one bounded SQLite outbox interval and advance only past a checked raw commit. |
| [product_dags.py](product_dags.py) | Airflow DAG definitions used by the verified per-product DAG entry points. |
| [product_layout.py](product_layout.py) | Version-two product bundles and their contract-derived, layer-local definitions. |
| [product_runtime.py](product_runtime.py) | Execute one product layer against a durable snapshot of its delivery's predecessor. |
| [records.py](records.py) | Validation shared by the reviewed, local source readers. |
| [release.py](release.py) | Verified artifacts and durable Airflow run bindings for the local scheduler. |
| [sla_monitor.py](sla_monitor.py) | Reconcile scheduled delivery deadlines independently of Airflow task execution. |
