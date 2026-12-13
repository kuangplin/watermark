# Watermark retail lab

For the migration workshop, start with [Meridian](../README.md#start-with-meridian). The tutorial below covers the original three-product project. Its totals and rules are separate.

Double-click [Open Watermark.command](../Open%20Watermark.command) on this Mac or open [Graph Lab](http://127.0.0.1:8765/#watermark) while the server is running. The connected workspace uses the three published products in [project](project/). The older Graph Lab question playground still uses its original independent fixture.

## First ten minutes

1. In **Graph**, choose Returns. Follow Store and Product to Sales and Inventory. The three products share two identifiers, giving six pairwise links. A shared key alone cannot establish whether a measure may be joined or compared across periods.
2. In **Ontology**, select inferred and filter by raw/returns. The inverse of dependsOn is impacts. Transitivity carries that relationship from the raw layer through trusted, refined and publication to the metric. Run SPARQL to retrieve the owner and grouping dimensions.
3. In **Mapping**, run Ontop. Look for Downtown/kettle with quantity 12. The R2RML row identifier uses both store and product. Transactions stay in DuckDB.
4. In **Query**, select store and filter by product=kettle. Expect Downtown 12 and Uptown 15. Remove the filter and expect 20 and 20. Inspect the SQL, parameters and warehouse run ID.
5. In **Metric studio**, change the expected fixture total from 40 to 41. Test the draft and observe the failure. Restore 40, change the unit, and look for a breaking field. Preview runs through the CLI. It never activates the draft. Exporting JSON produces valid YAML 1.2 for review. The shared test fixture sums to 40 for all three contracts. Each product's live totals are checked separately.
6. In **Lineage**, trace impact and inspect the actual trusted and refined SQL from the bound release. **Verification** shows the warehouse checks, example rows and SHACL. **History** shows the original Returns deployment and subsequent refresh.
7. In **Tool replay**, run the sequence. Click each of the four captured CLI responses. Durations include command startup. Changing the catalog revision during this sequence requires refreshing and retrying.

## What was built

The generated `project/source.duckdb` contains 12 synthetic observations in three tables. Each record is immutable within a feed. Identical retries collapse by event identity. The retail demo uses a single observation period and a single inventory snapshot. Do not append another full stock snapshot. The current transform would add it to the old one.

| Product | Downtown | Uptown | Total | Contract |
|---|---:|---:|---:|---|
| Sales | 150 | 120 | 270 | [sold_units](project/semantic/sales_analytics/product.yaml) |
| Returns | 20 | 20 | 40 | [returned_units](project/semantic/returns_analytics/product.yaml) |
| Inventory | 39 | 26 | 65 | [on_hand_units](project/semantic/inventory_analytics/product.yaml) |

DuckDB exports each feed as CSV. The standard Watermark CLI creates, builds, verifies, deploys, runs and verifies each publication. The authoring script replaces the equipment template's sample rules with retail contracts and named negative-quantity checks. No script inserts rows into Watermark's warehouse, edits receipts or writes to the registry. Each metric contract names shared dimension concepts explicitly.

## Reproduce from a clean directory

From the Graph Lab folder on this Mac, run the following. The local checkout is recorded in checkout.txt. To use a different checkout set WATERMARK_HOME. The optional runtime folder contains Java 21, Ontop 5.5.0 and DuckDB JDBC 1.3.2.0. The [framework tutorial](../Watermark-Lab/Tutorial.md) covers host tools, Java and the semantic CLI.

```sh
export WATERMARK_HOME="$(cd .. && pwd)"
printf '%s\n' "$WATERMARK_HOME" > Retail/checkout.txt
export PATH="$WATERMARK_HOME:$PATH"
# Run the MCP client and server against a disposable empty project.
Watermark-Lab/.agent/bin/python Retail/rehearse.py
# Exercise real data and model changes in another disposable project.
"$WATERMARK_HOME/.venv/bin/python" Retail/changes.py
# Or keep the project and inspect each stage.
target="$(mktemp -d)"
"$WATERMARK_HOME/.venv/bin/python" Retail/build.py "$target" seed publish activate
(cd "$target" && watermark semantic impact store --concept)
```

To connect another **trusted synthetic** local project, start a fresh server with `WATERMARK_PROJECT="$target" .venv/bin/python server.py` after stopping the existing server. The project must have semantic products registered using the new CLI. The browser serves the local user without authentication. Never point it at production data. The bridge permits registered names, fixed actions and draft previews. Publishing and rollback are CLI operations.

## The deterministic agent

[agent.py](agent.py) exposes two MCP tools in an isolated temporary directory. [rehearse.py](rehearse.py) is a scripted client. It invokes build_retail for seed, publish and activate, then uses inspect_retail to discover products, query metrics, run Ontop and check impact. The script compares all twelve rows, physical run IDs and independent totals. No model or external credentials are involved. Business intent, SQL and expected answers are authored in [build.py](build.py). The client does not infer them from arbitrary source data.

The following files are generated locally and stay out of the portable sample.

* `project/tool_calls.jsonl` records the initial 35 successful invocations for the persistent project.
* `rehearsal.json` contains MCP receipts from an independent scratch run. Its run IDs differ from the persistent lab.
* `change-evidence.json` includes intentional failures. Follow the exit codes through each recovery.
## Operate and recover

From Retail/project, run `watermark semantic catalog` to inspect current status and `watermark semantic history returns_analytics` to see activations. The lab uses --follow. Manual local deliveries trigger refresh. Poll for external publications with `watermark semantic watch --seconds 30`. Stop with Control-C. No background service is installed. Use `watermark semantic refresh` for one controlled retry. Physical deployments remain explicit. The [framework guide](../Watermark-Lab/Tutorial.md) covers expiration, breaking changes and rollback.

See [findings](FINDINGS.md) for the next engineering decisions.
