# Architecture and extension guide

The factory has two execution paths. The **build path** turns an approved contract into an accepted SQL revision and installs it in a workspace. The **delivery path** reads a particular input and updates a particular database using that workspace. Both paths call the same delivery implementation. During acceptance, the verifier controls the inputs and disposable databases. During ingestion, the operator supplies them.

## Layer-first data products

A version 2 contract describes one data product across three layers. Begin at the [equipment index](../examples/golden/equipment/pipelines/manifests/equipment.yaml). Follow its three links into the raw, trusted and refined equipment directories. Each layer declares its input, relation, DAG, trigger and local files in YAML. Each owns its DDL, SQL and zero-failing-rows quality check.

With the local CLI, one delivery calls the three stages in order. Airflow can invoke those same stages as independent DAGs. Raw captures the original delivery, records its verified release and materializes a typed snapshot. Trusted reads that delivery’s raw snapshot even if later raw runs have finished. Refined uses the corresponding trusted snapshot and commits its checked table and publication marker together. An older completion cannot replace newer analyst results. Stage receipts identify the product, delivery and release across restarts.

Watermark keeps internal snapshots and delivery evidence for retries. This local demonstrator is designed for bounded inputs; the extra storage and its retention policy matter when introducing larger histories. DuckDB is the local analytical engine. Compatibility with another warehouse requires proving its own DDL, SQL dialect and commit semantics.

## BigQuery deployment target

Watermark currently executes on DuckDB. BigQuery is the intended deployment target. A local verification receipt covers the local engine. A BigQuery release gate still needs implementation and a development project.

For BigQuery acceptance, the local controller should submit the candidate’s GoogleSQL against synthetic fixtures in an isolated development dataset. Dry-run eligible queries for early feedback. Execute the actual DDL, transforms and quality checks, replay a delivery and exercise a failed refined update. Compare analyst-visible rows and record the BigQuery job IDs against the candidate revision. Provision permanent tables before the transaction that updates the refined rows. Google documents this constraint and the limits of dry runs for scripts. [Google’s CI guidance](https://docs.cloud.google.com/bigquery/docs/continuous-integration-of-data-in-bigquery) · [Transactions](https://docs.cloud.google.com/bigquery/docs/transactions) · [Dry runs](https://docs.cloud.google.com/bigquery/docs/multi-statement-queries#dry-run_a_multi-statement_query)

## Version 1 delivery and shared build boundaries

The version 1 delivery path uses hexagonal architecture. The application core owns the sequence and defines the capabilities it needs as Python protocols, called ports. The composition root constructs the local implementations, called adapters, and passes them into the core. The core calls them through the protocols. A test can replace a warehouse or source in memory. Changing the analytical engine used by the whole factory also requires reviewing its SQL dialect, verifier and evidence readers.

```text
./pipe build or run                 ./pipe ingest
        │                                 │
  controller.runner                       │
        ├── Generator → coding worker      │
        └── independent verifier          │
                    │ case delivery       │ operator delivery
                    └─────────────┬───────┘
                      harness.pipeline.run_delivery
                                  │ injects local implementations
                      execution.execute_delivery
                                  ├── SourcePort    → LocalDelivery
                                  ├── WarehousePort → DuckDBWarehouse
                                  └── TracePort     → DeliveryTrace
```

The arrows show runtime calls. Source-code dependency points inward at the core boundary. `factory_core/execution.py` defines the protocols, value types and execution order using the standard library. `harness/pipeline.py` imports the concrete types for local use. The standards check reports `CORE_DEPENDENCY` when code in the core directly imports a forbidden infrastructure dependency such as DuckDB, SQLite, SQLGlot or the controller.

| Code | Responsibility | When to read it |
|---|---|---|
| [cli.py](../cli.py) | Parses commands, selects a workspace, registers contracts, selects the incoming route and waits when requested. | Add an operator action or inspect exact CLI behavior. |
| [factory_core/execution.py](../factory_core/execution.py) | Defines source, warehouse session and trace ports. Sequences one delivery through a commit. | Change the delivery lifecycle or port contract. |
| [harness/pipeline.py](../harness/pipeline.py) | Composes a source, DuckDB warehouse and delivery trace. Exposes the shared `run_delivery` entry point. | Wire a new implementation to the core. |
| [adapters](../adapters) | Provides local capture/decoding, DuckDB planning and execution, and coding-worker transports. | Add a reviewed source or change infrastructure. |
| [harness/contracts.py](../harness/contracts.py), [harness/standards.py](../harness/standards.py) | Validate contract shape and declared model paths, run linters and check core dependencies. | Change supported contract features or standards. |
| [controller/runner.py](../controller/runner.py), [controller/jobs.py](../controller/jobs.py) | Pin inputs, persist state, bound worker turns, invoke verification, reconcile and install files under lock. | Change lifecycle, recovery or installation. |
| [controller/agent.py](../controller/agent.py), [controller/verifier.py](../controller/verifier.py) | Produce worker context and validate proposals, or invoke the separate verifier process. | Integrate a coding worker or understand the acceptance boundary. |
| [harness/acceptance.py](../harness/acceptance.py), [harness/telemetry.py](../harness/telemetry.py) | Execute independent approved cases, capture per-delivery events and summarize them for local diagnosis. | Add an acceptance scenario or expose new evidence. |

## Trace a version 1 input from disk to a published row

Take a CSV row `r1,north,12` in the equipment fixture. The contract says `reading_id` identifies an immutable reading. One output row represents one site's distinct-reading count and peak temperature. A delivery goes through these steps in the order defined by `execute_delivery`.

| Stage | Port call | What becomes durable or visible |
|---|---|---|
| Plan | `warehouse.plan()` | A `ModelPlan` carries a revision fingerprint and the three statements. The DuckDB adapter parses and checks the SQL before opening the delivery session. |
| Land | `source.capture()`, `session.retain(...)` | One captured payload and its basename are retained with the delivery ID in `landed_equipment`. The source adapter defines the payload representation. |
| Raw | `source.rows(payload)`, `session.append_raw(...)` | The very same bytes are decoded into required typed fields. One raw transaction appends the entire valid delivery. Its `RawCounts` separates delivery and cumulative row counts. A malformed row rolls back that raw append. |
| Trusted | `session.begin_publication()`, `build_trusted(...)` | The derived transaction begins. Distinct source rows must have unique business keys. The proposed trusted query must produce precisely those facts with their declared types. `TrustedCounts` carries expected and actual counts. |
| Refined | `session.build_refined(...)` | The query implements per-site count and maximum. The warehouse checks the output schema, non-null fields and uniqueness of the output key. Acceptance can also compare the values against the approved examples. |
| Publish | `session.stage_publication(..., run_id)`, `commit_publication()` | The published table must equal the refined output, including multiplicities. A publication marker for this delivery and its row count commits with all three derived tables. |

If the same reading arrives twice, two raw rows document those occurrences, and one trusted fact feeds the site aggregate. If its immutable key arrives with a different temperature, both raw facts survive, the derived transaction rolls back and readers continue to see the last committed output. A process that dies after commit can leave an unfinished journal even though the marker exists. This is why status inspection can use both a journal and the original database. See [operations](operations.md) for the evidence routes.

### Port contracts for implementers

- **`SourcePort`** supplies a source name, captured bytes and an iterable of typed tuples decoded from those bytes. Columns follow the contract's declaration order. Separating capture from decode lets the factory retain malformed deliveries and lets a source reader avoid reopening a changing input mid-delivery.
- **`WarehousePort` and `WarehouseSession`** separate planning from storage operations. The session commits landing and complete raw batches independently of the derived transaction. Closing a session discards pending work. The `before_commit` hook in the execution path lets the verifier kill a child process after the publication marker has been staged.
- **`TracePort`** supplies the delivery ID and stage/event methods. `step` yields a metrics dictionary. The SQLite implementation adds timestamps, durations and failure details, and writes independently of warehouse commits. A trace write error warns the operator and disables further writes for that delivery.
- **`Generator`** is a different port on the build path. The inputs are a job directory and structured context. Outputs contain a SQL repair, owner question or blocker. A transport can produce proposals without implementing warehouse or source methods. See the [coding-worker protocol](worker.md).

The DuckDB implementation lives in [adapters/duckdb_analytics.py](../adapters/duckdb_analytics.py). It resolves model dependencies with SQLGlot and restricts a model to a single read-only SELECT over its immediate predecessor. Each connection disables external access, locks its configuration and uses one thread and a 256 MB DuckDB memory setting. The warehouse stores all captured payloads separately from raw typed rows and performs the data transaction. The SQLite journal and controller store are separate databases with different durability purposes.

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

### Replace a warehouse, trace sink or worker

For a different **warehouse**, implement the two warehouse protocols and preserve each commit boundary above. Decide which SQL dialect the generator will emit, how to validate a SELECT and its lineage, and how to enforce duplicate, type and grain checks. Wire it at the composition point, adapt the validator, independent case reader and publication-marker reconciliation to the new engine, then prove restart behavior with an actual interrupted transaction. Switching engines changes more than opening a new connection.

For a different **trace sink**, implement `step` and `mark` with a stable per-delivery ID. Preserve ordering and the distinction between a stage ending and a transaction committing. Extend the `runs` and `logs` readers if the storage format changes. Verify the operator can diagnose an interrupted delivery even when the sink has an incomplete final stage.

For a different **coding runner**, the existing `--worker-command` adapter can invoke a program that implements the versioned JSON exchange. Implement and exercise that exchange, select it when launching a new job, and use the same independent verifier. A native adapter can also implement the `Generator` protocol. Provider setup, command arguments, stderr and timeouts are covered by the [worker guide](worker.md).

For execution policy changes start with [test_execution_ports.py](../tests/test_execution_ports.py), which exercises order and interruption using in-memory ports. For storage or source changes follow those tests with [runtime tests](../tests/test_runtime_generic.py) and [acceptance tests](../tests/test_acceptance_generic.py) against real files. [Controller tests](../tests/test_controller_generic.py) cover worker replies, receipts and guarded apply. Run the complete suite from the checkout before declaring an extension operational.

## Version 1 manifests

Registration writes a pipeline index under `pipelines/manifests/NAME.yaml`, a DuckDB raw table definition under `pipelines/ddl/` and a published-key check under `pipelines/checks/`. The approved contract determines all three. The manifest names the three editable transformations and the acceptance cases. During a delivery, DuckDB creates the typed raw table from that DDL. Before publication commits, the grain check must return zero duplicate keys. The shared runtime also enforces schema, required values, trusted identity and agreement between refined and published rows.

Checking a pipeline compares its generated artifacts against the approved contract and checks each model's immediate predecessor. Removing one of the files or changing a check fails validation. A pre-manifest workspace with none of the three files uses the same generated definitions in memory. Registering the same contract again materializes them. New registrations cannot change the shared Airflow schedule. The scheduled release records the DAG source alongside the contract, DDL, check, SQL and input digest. Promotion requires a matching installed DAG, then verifies the release. Retries reuse the pinned data and models. Airflow itself runs its installed DAG code.
