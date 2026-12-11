# Architecture and extension guide

The factory has two execution paths. The **build path** turns an approved contract into an accepted SQL revision and installs it in a workspace. The **delivery path** reads a particular input and updates a particular database using that workspace. Both paths call the same delivery implementation. During acceptance, the verifier controls the inputs and disposable databases. During ingestion, the operator supplies them.

[Follow one equipment reading](walkthrough.md) through the Python calls, SQL tables and logs.

## Python dependency boundaries

The static import gate checks the dependency direction of authored Python in production packages, example products and tooling. An `ARCH_IMPORT` finding identifies the source role, imported module and source line. The checker reads the files supplied by the caller, so a staged check examines the index snapshot. It follows ordinary Python imports, including relative imports and imports inside functions. Subprocess commands, dynamically constructed imports and runtime database behavior require separate checks.

| Boundary | Responsibilities and allowed direction |
|---|---|
| Shared rules | `harness/contracts.py`, `harness/metadata.py`, `pipelines/common/product_layout.py`, `errors.py` and `records.py` describe contracts, layouts, failures and input typing. The source readers call the shared rules. New modules in the shared packages start with the core permissions. Core can use ordinary libraries such as PyYAML. Concrete storage, scheduler, process, CLI, console and product dependencies are rejected. |
| Source and storage adapters | `adapters/` implements source capture, decoding, warehouse operations and worker invocation. SQLite and DuckDB belong here. The legacy `adapters.records` import exposes the canonical shared input types. Adapter code may use other adapters and shared rules. Imports of workflow, CLI and console modules fail the gate. |
| Delivery composition | `product_runtime` selects the source and warehouse adapters and writes telemetry. `incremental` coordinates capture and warehouse state. `release` coordinates verification, incremental delivery and stage execution for scheduled runs. These particular modules have explicit permissions under `pipelines/common/`. The directory also contains pure rules with narrower permissions. |
| Scheduler and product declarations | A product DAG imports the shared `product_dags` factory. The factory imports Airflow and runs the stage entry point. The Airflow UI plugin may depend on Airflow. Product declarations cannot reach into the warehouse implementation. |
| Build, verification and operator entry points | `controller/runner.py` assembles the worker, journal, verifier and delivery dependencies. `harness/acceptance.py` drives real delivery stages and disposable storage. The CLI and console consume their declared workflow and inspection dependencies. The console currently reads some database state directly. |
| Repository checks | `code_docs` and `architecture_rules` own static policies. `sqlite_style` and `asset_style` invoke format tools. `standards` also uses the product SQL compiler from the runtime. `repository_style` composes the checks. The dependency gate keeps formatter execution out of shared policy modules. |

The dependency roles and permitted edges live in [the architecture checker](../harness/architecture_rules.py). When introducing a concrete integration, classify its module there and add a test demonstrating both its intended dependency and a forbidden reverse import. The role map records the current mixed runtime and validation modules explicitly.

## Layer-first data products

A version 2 contract describes one data product across three layers. Begin at the [equipment index](../demo/equipment/pipelines/manifests/equipment.yaml). Follow its three links into the raw, trusted and refined equipment directories. Each layer declares its input, relation, DAG, trigger and local files in YAML. Each owns its DDL, SQL and zero-failing-rows quality check.

With the local CLI, one delivery calls the three stages in order. Airflow can invoke those same stages as independent DAGs. Raw captures the original delivery, records its verified release and materializes a typed snapshot. Trusted reads that delivery’s raw snapshot even if later raw runs have finished. Refined uses the corresponding trusted snapshot and commits its checked table and publication marker together. An older completion cannot replace newer analyst results. Stage receipts identify the product, delivery and release across restarts.

Watermark keeps internal snapshots and delivery evidence for retries. This local demonstrator is designed for bounded inputs; the extra storage and its retention policy matter when introducing larger histories. DuckDB is the local analytical engine. Warehouse clients open file-backed databases through the DuckDB adapter. It holds a shared lock for a read-only connection or an exclusive lock for a writer on the adjacent `.product.lock` file until DuckDB closes. Multiple readers can inspect the warehouse concurrently. Keep the lock file in place while clients are running. Compatibility with another warehouse requires proving its own DDL, SQL dialect and commit semantics.

## BigQuery deployment target

Scheduled releases write the timestamp from the durable stage receipt to the [completion journal](../pipelines/common/completion.py). The [deadline monitor](../pipelines/common/sla_monitor.py) reads that journal and enrolls active releases independently so that invalid historical metadata cannot block another product.

Watermark currently executes on DuckDB. BigQuery is the intended deployment target. A local verification receipt covers the local engine. A BigQuery release gate still needs implementation and a development project.

For BigQuery acceptance, the local controller should submit the candidate’s GoogleSQL against synthetic fixtures in an isolated development dataset. Dry-run eligible queries for early feedback. Execute the actual DDL, transforms and quality checks, replay a delivery and exercise a failed refined update. Compare analyst-visible rows and record the BigQuery job IDs against the candidate revision. Provision permanent tables before the transaction that updates the refined rows. Google documents this constraint and the limits of dry runs for scripts. [Google’s CI guidance](https://docs.cloud.google.com/bigquery/docs/continuous-integration-of-data-in-bigquery) · [Transactions](https://docs.cloud.google.com/bigquery/docs/transactions) · [Dry runs](https://docs.cloud.google.com/bigquery/docs/multi-statement-queries#dry-run_a_multi-statement_query)

## Follow a delivery

The CLI enters through [run_delivery](../harness/pipeline.py). Airflow's layer DAGs invoke the same [stage runtime](../pipelines/common/product_runtime.py) one stage at a time. The equipment example illustrates what each transaction records.

| Stage | Input | Durable result |
|---|---|---|
| Raw | The CSV reader captures the file once. | The runtime binds the payload, release and pre-delivery raw history in DuckDB. A successful raw transaction appends all typed observations, including repeats, and records the delivery's raw snapshot. |
| Trusted | The raw snapshot for this delivery. | The trusted transform must return every distinct immutable fact. A conflicting reading ID fails the check and leaves the previous trusted result visible. |
| Refined | The trusted snapshot for this delivery. | The runtime checks the declared schema, result key and layer checks. The latest generation updates the analyst table and records a publication marker in the same transaction. An older generation can complete with a superseded receipt. |

With the equipment input, north has two distinct readings of 12 °C. Replaying the file adds observations to raw. Trusted still contains the same two north facts, and refined still reports a count of two and peak of 12. A stage retry with the same delivery and release returns its committed receipt. The SQLite event journal and DuckDB publication marker provide separate evidence when a process exits between the database commit and its final log event. See [operations](operations.md).

## Follow a coding proposal to installation

1. `create` or `build` validates the contract and registers it at `contracts/NAME/contract.yaml` in the selected workspace. This selects the source reader, immutable input identity, output schema and acceptance examples.
2. The controller captures the existing editable modules, if present, as the baseline. It pins the approved contract and verification code, requirements, linter configuration and diagnostic skill. A launch key includes both code revisions, the workspace, request, budget and worker selection.
3. Verification starts on the baseline. Missing modules or a failing check produce a receipt. A coding turn receives this failure, the contract, module paths, required predecessors, current SQL, style rules, diagnostics and any agreed clarification.
4. The controller validates each proposed edit against the declared module names, writes complete replacements into a new snapshot and runs the pinned local verifier in a separate process. The worker cannot accept its own response. The job records the verifier's result, seed and hashes. The checker's knowledge of business meaning comes from the approved examples, so an underspecified case can admit multiple implementations.
5. Applying a passing job checks the receipt, snapshot, pinned bundle and launch baseline. The installer acquires an exclusive workspace lock and uses a marker to recover if the process dies partway through installing the accepted SQL. Ingestion and checking take a shared lock. A successful install changes the workspace. The next explicit `ingest` writes the database.

One OS account runs these components. Hash checks detect revisions that differ from the recorded state, and the SQL planner restricts generated queries. A custom command worker is a trusted executable that runs with its caller's filesystem permissions. Pinned Python source and configured worker paths provide traceability. The optional model provider, Python environment and external worker binaries still have their own version and availability requirements.

## Extend the factory at the smallest relevant boundary

### Add a new pipeline on an existing source

For a per-room **peak wattage** report, adopt an input key such as the owner's stable observation ID. Include two observations for one room where the larger wattage arrives first, another room, and a replay of the same observation. Have the owner establish exact expected room/peak pairs. Write a version 2 YAML contract with those fields and cases. `./pipe --workspace DIR build room_peaks --contract FILE` can generate and verify the SQL. Application materializes the following modules in that workspace.

```text
contracts/room_peaks/contract.yaml
pipelines/manifests/room_peaks.yaml
pipelines/raw/room_peaks/layer.yaml
pipelines/trusted/room_peaks/transform.sql
pipelines/refined/room_peaks/transform.sql
```

The input and warehouse adapters create `raw_room_peaks` from the approved fields. The coding worker writes trusted and refined transformations. Adding another domain on a supported source usually ends at this boundary. Ingest an agreed sample, read `refined_room_peaks` and compare its rows. See the [contract format](contracts.md) and [verification guide](verification.md).

### Add a source format, for example TSV

1. Define the delivery boundary, encoding, header rules, value mapping and retained representation. For a TSV file, retaining the original bytes gives each parse error a reproducible source. Decide how a malformed record is reported with its source row.
2. Implement the reader in `adapters/`. Reuse shared typing and header checks where their semantics agree. Route the new kind in `adapters/__init__.py` and explicitly allow its reviewed options in contract validation.
3. Add independent fixture serialization in `harness/acceptance.py`. The verifier currently writes CSV, SQLite and Pub/Sub deliveries from contract rows. A TSV test must go through the new real reader and also create invalid input.
4. Exercise identical replays, two distinct equal-valued facts, key conflicts, malformed input and interruption before commit with the new source. Check exact landed bytes or the agreed snapshot representation. Run the verification and runtime suites, document the semantics in [sources](sources.md), then build a fresh example workspace with the normal CLI.

### Change the execution engine or worker

A warehouse change touches the [stage runtime](../pipelines/common/product_runtime.py), generated [layer definitions](../pipelines/common/product_layout.py), SQL validation, independent acceptance reads and publication-marker reconciliation. Exercise all three stage transactions, replay and interruption against the proposed engine. For a trace change, preserve delivery and attempt identity, stage ordering and reconciliation with DuckDB. [Product runtime tests](../tests/test_product_runtime.py) exercise the stage handoffs.

A coding runner can use the existing `--worker-command` adapter to return complete SQL proposals. The controller pins the candidate and invokes the independent verifier. See the [worker protocol](worker.md) for command arguments, stderr and timeouts.
