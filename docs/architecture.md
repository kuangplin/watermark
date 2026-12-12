# Architecture and extension guide

Watermark turns a report definition into checked rows in DuckDB. An author defines a pipeline. A **release** freezes a version of that definition for an environment. A **delivery** applies one release to one input. A **publication** makes the checked result visible to readers.

Suppose you deploy a new way to count returns at 9 a.m. The next raw run picks up the new release. Until its refined stage publishes, readers still see the previous report. This is why [status](../watermark_project/operations.py) shows both the active release and the release behind the visible rows.

| Question | Start here |
|---|---|
| Which pieces run on my machine? | [System architecture](#system-architecture) |
| What happens when I change a pipeline? | [Process architecture](#process-architecture) and [release sequence](#release-sequence) |
| Where do the rows and evidence live? | [Data architecture](#data-architecture) and [revision identifiers](#trace-the-revision-across-components) |
| What happens if a stage fails? | [Delivery sequence](#delivery-sequence) and [retry](#what-happens-on-retry) |
| Where should I add a rule or adapter? | [Extension guide](#extend-the-factory-at-the-smallest-relevant-boundary) |

For a runnable introduction, use the [onboarding exercises](../ONBOARDING.md) and [project command reference](projects.md). To trace a single row in the lower-level workspace, [follow one equipment reading](walkthrough.md).

## System architecture

The project commands run on the host. A manual delivery and a scheduled delivery use the same release and stage code. Airflow adds scheduling, task retries and handoffs. The verifier uses the same stage code against disposable inputs and warehouses.

```mermaid
flowchart TB
    A[Pipeline author] --> P[Project CLI]
    P -->|Compile| B[Version 2 workspace]
    B -->|Check examples| V[Independent verifier]
    V -->|Exercise stages| T[(Disposable DuckDB)]
    B -->|Package| D[Deployment]
    D -->|Verify package| V
    D -->|Activate release| C[(Release catalog)]
    D -->|Install DAG files| F[Airflow]
    P -->|Manual run| R[Delivery runtime]
    F -->|Run stage| R
    C -->|Pinned package| R
    S[Source adapter] -->|Captured input| R
    R -->|Commit stages| W[(Environment DuckDB)]
    R -->|Log evidence| J[(Local journals)]
    W -->|Refined rows| U[Report reader]
    J --> H[Status and Console]
    C --> H
    W --> H
```

- **Project.** The [launcher](../watermark) calls the [dispatcher](../watermark_project/__main__.py). The [compiler](../watermark_project/project.py) reads one author folder and produces a version 2 workspace. The [operations service](../watermark_project/operations.py) selects a package and environment.
- **Scheduler.** `watermark serve` mounts one environment into a foreground container. [Startup](../environment/start.sh) restores DAG files from the [active catalog](../watermark_project/scheduler.py), then runs Airflow, Console and the deadline monitor. The separate `./watermark up` demo uses its own volume. See [setup](setup.md).
- **Warehouse.** [run_stage](../pipelines/common/product_runtime.py) delegates source decoding and warehouse operations to [reviewed adapters](../adapters/README.md). The [DuckDB adapter](../adapters/duckdb_analytics.py) holds a shared read lock or an exclusive write lock on the adjacent `.product.lock` file until the connection closes. Keep that file in place.
- **Observation.** The CLI and [Console](../watermark_console/server.py) share [product health](../pipelines/common/health.py). They compare warehouse evidence with release and feed state. The [deadline monitor](../pipelines/common/sla_monitor.py) checks scheduled expectations independently of task logs.

### Boundaries of the local system

The project directories `.watermark/local/`, `.watermark/staging/` and `.watermark/production/` separate state under one operating-system account. The production setting exercises promotion rules locally. A digest identifies bytes. Independent reviewer identity would require a separate authorization mechanism. Use synthetic data for the rehearsal. The local Airflow UI grants administrative access to local visitors.

Keep `.watermark/` private. It can contain original source bytes, compiled SQL, worker history, receipts and complete report snapshots. Capture can hold a full input in memory and derived stages rebuild from accumulated raw history. Set size, retention, backup and access policies before using larger or sensitive sources. See [operating limits](operations.md#operating-limits).

## Process architecture

### From contract to published rows

Follow a normal change through the project commands. Each box names the decision made at that step. You can run `verify` before deployment for early feedback. Deployment independently verifies its frozen copy.

```mermaid
flowchart TD
    Edit[Edit pipeline files] --> Build[Build and check SQL]
    Build --> Verify{Checks pass?}
    Verify -->|No| Edit
    Verify -->|Yes| Deploy[Deploy to staging]
    Deploy --> Run[Run in staging]
    Run --> Read{Read confirmed?}
    Read -->|No| Inspect[Inspect failed check]
    Inspect -->|Fix the definition| Edit
    Inspect -->|Retry same run| Run
    Read -->|Yes| Decide{Approve release?}
    Decide -->|No| Hold[Keep production unchanged]
    Decide -->|Yes| Promote[Gate and deploy to production]
    Promote --> Deliver[Run manually or on schedule]
    Deliver --> Observe[Verify report and monitor SLA]
```

| Project operation | What success establishes |
|---|---|
| `create NAME` | A runnable starter folder exists. The owner still needs to agree on identity, corrections, output grain and examples. |
| `build NAME` | The generated definitions and SQL pass static checks. A selected `--worker-command` also invokes the [repair controller](#follow-a-coding-proposal-to-installation). |
| `verify NAME` | The SQL passed the [acceptance suite](../harness/acceptance.py) against approved fixtures. The receipt includes column lineage and a replay seed. |
| `deploy NAME` | The environment has an active, verified package for new runs. Existing bindings and visible rows are preserved. |
| `run NAME` | The command ran the stages for the selected delivery. The first local run can deploy automatically. Later edits need an explicit deployment. |
| `verify NAME --env staging` | The current candidate matches the active release and readable report in staging. The [target check](../watermark_project/operations.py) also requires a report covering the latest bound capture and committed raw history, confirmed incremental coverage when present and no open deadline incidents. |

### Release sequence

The [release module](../pipelines/common/release.py) captures the contract, generated files, model SQL, checks and input metadata in a manifest. Its SHA-256 is the release ID. A fixed file contributes its name and checksum, and the catalog retains its bytes. Watched files and SQLite outboxes contribute the live input mode and name. Their actual deliveries are captured at run time.

```mermaid
sequenceDiagram
    actor A as Operator
    participant P as Project CLI
    participant V as Verifier
    participant C as SQLite catalog
    participant D as DAG directory
    A->>P: Deploy or roll back
    alt New candidate
        P->>P: Freeze candidate
    else Rollback
        P->>C: Read prior activation
        C-->>P: Package and proof
    end
    P->>P: Check compatibility<br/>and target policy
    opt Production
        P->>P: Check approval<br/>and staging read
    end
    P->>V: Test frozen files
    alt Verification fails
        V-->>P: Failed check
        P-->>A: No change
    else Verification passes
        V-->>P: Passing receipt
        P->>C: Begin transaction and select release
        P->>D: Install DAG files
        alt Install or commit fails
            P->>C: Roll back transaction
            P->>D: Restore previous files
            P-->>A: Report failure
        else Installation succeeds
            P->>C: Commit selection
            P-->>A: Active release ID
        end
    end
```

**Policy.** The [deployment service](../watermark_project/operations.py) compares the candidate interface with the active release, including ordered columns, keys, corrections and input mode. Production also requires the exact approval digest, owner, service-level agreement (SLA), reviewed non-PII fields and a confirmed staging report. See [promotion instructions](projects.md#promote-an-exact-release).

**Failure boundary.** The catalog commits package retention, activation history and the active pointer together. Filesystem changes sit outside SQLite's transaction. The installer restores earlier files on a caught error. Following process loss, scheduler startup reconstructs the generated directory from committed releases.

**Rollback.** Reactivating an earlier package changes the selection for new raw runs. An already assigned run keeps its package. Warehouse history and source checkpoints survive. To inspect what an older delivery produced, use [isolated backfill](#what-happens-on-retry).

## Data architecture

### Layer-first data products

Authors work in `pipelines/NAME/`. The compiler expands `pipeline.yaml`, the two test lists, downstream transforms and named SQL checks into `.watermark/build/NAME/REVISION/`. The generated tree uses the same layout as the lower-level `./pipe` workspace. Follow the [equipment manifest](../demo/equipment/pipelines/manifests/equipment.yaml) into each layer's `layer.yaml`. Each layer declares the relation, predecessor, DAG, schema, DDL, transformation and checks.

In the Store Returns example, a correction passes through both the warehouse and an independent check against producer totals. Solid arrows carry observations or derived rows. Dotted arrows carry evidence.

```mermaid
flowchart TD
    Source[Store database] --> Changes[Return changes]
    Source --> Lines[Current return lines]
    Changes --> Capture[Freeze one outbox interval]
    Lines --> Totals[Totals by store and product]
    Capture --> Raw[Raw history including corrections]
    Raw --> Trusted[One winning revision per return line]
    Trusted --> Candidate[Sum units by store and product]
    Candidate --> Check{Report checks pass?}
    Totals -.->|Expected report digest| Check
    Check -->|No| Preserve[Keep prior report]
    Check -->|Yes and current| Public[Refined report]
    Check -->|Newer generation won| Private[Retain private snapshot]
    Public --> Probe[Read through a fresh connection]
    Public -.->|Marker and receipt| Probe
    Probe -.->|Rows equal checked snapshot| Confirm[Confirmed delivery]
```

The [producer view](../demo/store_returns/seed.py) computes totals independently of the outbox. [Raw configuration](../demo/store_returns/pipelines/raw/store_returns/layer.yaml) identifies required stores. The [capture code](../pipelines/common/incremental.py) reads changes and expected totals in one source transaction. Raw saves the cursor range and digest in its receipt. Trusted and refined inherit that evidence. The [refined check](../demo/store_returns/pipelines/refined/store_returns/checks/reconcile_returned_units.sql) compares the sums with trusted facts. The runtime also compares the whole candidate with the producer digest. A mistake shared by both source representations can still pass.

### Where to look for evidence

Paths are relative to `.watermark/ENV/` in a project. The warehouse and its adjacent journals live in `products/`.

| Store | Durable records | Question it answers |
|---|---|---|
| `scheduled-releases.sqlite` | `releases`, `active`, `activations`, `assignments` and `run_intervals` | Which release was selected for this raw DAG run? What would a new run select? |
| `products/warehouse.duckdb` | `watermark_state.deliveries`, `watermark_state.stages` and private stage snapshots | Which payload and generation were bound? Which stages committed for this run? |
| Same DuckDB file | `main.refined_NAME` and `main.pipeline_publications` | Which rows are visible and which run committed the marker? |
| `products/warehouse.duckdb.runs.sqlite` | Events by run, stage and execution attempt | Which operation failed, with what measured result? |
| `products/warehouse.duckdb.incremental.sqlite` | Frozen outbox pulls, acknowledgments, feed health and read confirmations | How far have capture, publication and readback advanced? |
| `file-arrivals.sqlite` | Interval-specific file observations and cutoff decisions | Which watched file arrived for this interval? |
| `sla-monitor.sqlite` | Expected deadlines, completion times and notification records | Was the file, stage or confirmed product late? |

### Trace the revision across components

| Identifier | How to follow it |
|---|---|
| Product revision | [Layout](../pipelines/common/product_layout.py) hashes the contract, column order and product files. [Lineage](../harness/lineage.py) and `./pipe` deliveries use this value. |
| Release ID | The manifest digest identifies the selected package, including input metadata. Two fixed files with different bytes can have the same product revision and different release IDs. |
| Raw run key | The catalog binds the raw DAG name and run key to a release. Pass the original key to `watermark run NAME --run-id KEY` for a retry. |
| Delivery ID | [product_token](../pipelines/common/release.py) hashes the raw DAG and run key. Trusted and refined must present the matching token and downstream run name. |
| Warehouse run UUID | [run_stage](../pipelines/common/product_runtime.py) derives it from the product and delivery ID. Use this UUID with `watermark logs NAME --run UUID`. |
| Generation | An increasing number per product orders raw bindings. A newer completed downstream generation prevents an older one from replacing its public results. |
| Execution ID | A fresh identifier distinguishes attempts for the same logical run and stage in [telemetry](../harness/telemetry.py). |

The [build comparison](../controller/jobs.py) matches local installation evidence to execution history. For a worked lookup, see [Which revision ran?](operations.md#which-revision-ran).

## Follow a delivery

### Delivery sequence

The [Airflow DAG factory](../pipelines/common/product_dags.py) schedules raw and triggers each successor after a successful task. Each DAG calls [run_product](../pipelines/common/release.py) with one stage. A manual project run calls the same function three times in order. Each call reconstructs the pinned package and checks its binding. The diagram follows a new delivery through the refined decision.

```mermaid
sequenceDiagram
    participant R as Raw
    participant C as Catalog
    participant W as DuckDB
    participant T as Trusted
    participant F as Refined
    participant P as Read probe
    R->>C: Pin release
    C-->>R: Pinned package
    R->>W: Bind input and baseline
    R->>W: Commit raw and receipt
    R->>T: Pass token
    T->>C: Validate binding
    T->>W: Read raw snapshot
    T->>W: Commit facts<br/>and receipt
    T->>F: Pass token
    F->>C: Validate binding
    F->>W: Check report against trusted snapshot
    alt Invalid report
        F->>W: Roll back refined
    else Newer report exists
        F->>W: Commit superseded snapshot and receipt
    else Current report
        F->>W: Commit report, marker and receipt
        F->>P: Check this run
        P->>W: Compare rows with checked snapshot
        alt Exact match
            P-->>F: Read confirmed
        else Read fails or newer run wins
            P-->>F: No confirmation
        end
    end
```

A raw or trusted failure stops the handoff at that stage. Completed predecessor transactions remain available. The initial input binding has its own transaction. Each stage then commits independently. The [workspace ingestion path](../harness/pipeline.py) also calls `run_stage` three times, with a local product revision and no scheduled catalog. Explicit `ingest-upstream` additionally pins a successful upstream snapshot by UUID.

| Stage | What it reads | What it preserves |
|---|---|---|
| Raw | Captured input plus the pre-delivery baseline | Typed observations, including repeats, appended once per committed delivery. |
| Trusted | This delivery's raw snapshot | Distinct immutable facts or the winning correction for each key. A conflicting value at the same identity and rank fails the check. |
| Refined | This delivery's trusted snapshot | Checked rows at the output grain. A superseded run keeps its own snapshot and receipt while readers see the newer report. |

In [equipment](walkthrough.md), two distinct north readings are both 12 °C. Submitting that file as a new delivery appends observations to raw history. Trusted still contains two north facts. The report still shows count 2 and peak 12 °C.

### What counts as a successful scheduled delivery?

Follow [one return correction](../demo/store_returns/README.md#follow-one-return-from-source-to-reader). The initial report shows two Downtown kettles through cursor 4. A correction adds five. These are three separate observations of the same delivery.

| Evidence | Captured | Published | Read confirmed | What a reader knows |
|---|---:|---:|---:|---|
| Raw committed | 5 | 4 | 4 | The old report still shows two kettles. |
| Refined committed | 5 | 5 | Pending | Seven kettles have been published. Readback for this delivery is outstanding. |
| Exact read succeeded | 5 | 5 | 5 | The checked version with seven kettles has been read successfully. |

[Publication lookup](../adapters/publication.py) requires the newest refined receipt and its matching marker. The read probe compares every public row with the checked snapshot on a new read-only connection. An empty poll can reuse a cursor, so the [incremental ledger](../pipelines/common/incremental.py) also matches the product, release, delivery and run. A confirmed feed requires the latest successful poll to match the visible delivery and have zero backlog at that poll.

The [completion journal](../pipelines/common/completion.py) records stage times by scheduled interval. A manual project CLI run can prove a release is readable without satisfying a scheduled interval. The Airflow task forwards the raw interval end to the runtime. It does not independently check whether a person triggered the DAG. Restrict direct triggers when using this ledger for deadline reporting. The product time comes from the successful read. The [monitor](../pipelines/common/sla_monitor.py) enrolls expected intervals from the release schedule and compares those times to deadlines. Store Returns allows 900 seconds after the hourly boundary. An edit just after a poll can wait nearly another hour before capture. A downstream dashboard cache needs separate measurement.

### What happens on retry?

1. [`_bind`](../pipelines/common/product_runtime.py) saves the first raw payload and baseline before parsing. A retry with the same delivery can reuse them even after a later input arrives.
2. `run_stage` returns an existing receipt when the stage already committed. A fresh attempt gets a new execution ID. A retry of committed raw cannot append the same batch again.
3. Otherwise `_execute` runs the checks and `_publish` updates eligible public rows. A failed stage transaction keeps earlier commits intact. A crash after commit can leave the event journal incomplete. The [warehouse reconciliation](../adapters/duckdb_analytics.py) checks the database marker before reporting success.

**What if raw completes out of order?** Suppose generation 8 binds its input but raw stops before commit. A report for generation 7 can remain visible, yet it cannot prove generation 8 passed. Now suppose generation 9 publishes before a retry of 8 appends its raw batch. The visible report for 9 predates that append. Target verification blocks until a new delivery covers the full history.

**Backfill** reconstructs historical results in a separate DuckDB file. [Replay](../watermark_project/replay.py) validates retained packages and payloads and rebuilds raw history in generation order. For each requested generation it compares the rebuilt raw row count with the original receipt before running trusted and refined. In the example above, replaying 9 with the late batch from 8 would change the original count. Watermark refuses that replay. A later generation containing both batches can still be replayed. The live report and outbox checkpoint stay untouched.

Use the [Activity logs walkthrough](../watermark_console/README.md#trace-one-delivery-in-activity-logs) for a visual trace. The [runtime](../tests/test_product_runtime.py), [scheduled release](../tests/test_scheduled_release.py) and [readiness](../tests/test_report_readiness.py) tests exercise the transaction boundaries, retries and failed confirmations.

## Follow a coding proposal to installation

A plain project build checks the supplied SQL. Explicit `watermark build NAME --worker-command ...` and the lower-level `./pipe` build controller support a bounded repair loop. Both trusted and refined queries are worker-editable. The approved examples and checks stay fixed.

```mermaid
sequenceDiagram
    participant C as Controller
    participant V as Verifier
    participant W as SQL worker
    participant S as Workspace
    C->>S: Pin contract, definitions and baseline SQL
    loop Baseline and each proposed revision
        C->>V: Test candidate
        V-->>C: Return receipt
        opt Failed and budget remains
            C->>W: Send failure and SQL
            W-->>C: Edits, question or blocker
        end
    end
    opt Accepted and baseline unchanged
        C->>S: Install the accepted SQL
    end
```

1. [Controller startup](../controller/runner.py) pins the approved contract, verification code, requirements, linter configuration and diagnostic skill. A launch key includes the baseline, trusted bundle, workspace, request, budget and worker selection.
2. A [separate verifier process](../controller/verifier.py) tests the baseline first. The [acceptance suite](../harness/acceptance.py) exercises approved rows, reordered replay, named rejections, handoffs, crash recovery, malformed inputs, applicable conflicts and lineage. The owner defines business correctness through examples. Include cases that distinguish plausible implementations.
3. The worker receives failure evidence and can propose complete SQL replacements, ask for clarification or stop with a blocker. The controller validates module names, saves a new snapshot and sends it back to the verifier. Installation requires a passing receipt for that exact candidate.
4. `runner.apply` checks the approved bundle, receipt, snapshot and launch baseline under a workspace lock. A marker supports interrupted installation recovery in that workspace. Project repair checks for intervening author edits and copies accepted changes back to the author folder. Deployment is a separate operation.

A custom command worker runs with its caller's filesystem permissions. Choose a trusted executable and review which examples and diagnostics the provider receives. The SQL planner restricts candidate queries. The pinned job bundle records verification code, while Python, installed dependencies and external worker binaries have separate version and availability requirements. See the [worker protocol](worker.md).

## Python dependency boundaries

The [architecture checker](../harness/architecture_rules.py) reads ordinary Python imports, including relative and function-local imports. An `ARCH_IMPORT` finding reports the source role, imported module and line. The staged gate checks the selected index snapshot. Dynamic imports, subprocess behavior and database transactions need separate tests.

| Boundary | Responsibility and direction |
|---|---|
| Shared rules | [Contracts](../harness/contracts.py), [metadata](../harness/metadata.py), [layout](../pipelines/common/product_layout.py) and [records](../pipelines/common/records.py) describe the data and validate declarations. Core rules stay independent of storage, scheduling and UI. |
| Adapters | [Adapters](../adapters/README.md) implement source readers, warehouse operations and worker invocation. They depend on shared rules and other adapters. |
| Delivery | The runtime combines adapters and telemetry. Incremental capture coordinates the producer and warehouse. Release management combines verification, capture and stage execution. |
| Scheduler | Generated DAGs call the shared DAG factory. The factory imports Airflow and starts stage processes. Domain SQL and warehouse behavior stay outside DAG code. |
| Project and Console | Project commands compose authoring, verification, releases and health. Console reads deployment and warehouse evidence through shared health and inspection functions. |
| Repository checks | Documentation and import rules live in policy modules. Formatter adapters invoke tools. [Repository style](../harness/repository_style.py) assembles these checks. |

Assign a role to a new integration, then test an intended dependency and a prohibited reverse import as in [the architecture tests](../tests/test_architecture_rules.py).

## Extend the factory at the smallest relevant boundary

### Add a new pipeline on an existing source

For a per-room peak wattage report, choose a stable observation ID. Include two readings where the larger value arrives first, another room and a replay. Specify exact expected room and peak pairs. Start with `watermark create room_peaks`, replace the example definition, inputs, tests and SQL, then follow the [project guide](projects.md). You can add a rule and its named rejection entirely inside that pipeline's folder.

In an existing workspace, `./pipe --workspace DIR build room_peaks --contract FILE` can generate and verify the SQL. After installation, follow the files in order.

```text
contracts/room_peaks/contract.yaml
pipelines/manifests/room_peaks.yaml
pipelines/raw/room_peaks/layer.yaml
pipelines/trusted/room_peaks/transform.sql
pipelines/refined/room_peaks/transform.sql
```

Ingest an agreed sample and compare `refined_room_peaks` with the expected rows. See [contracts](contracts.md) and [verification](verification.md).

### Add a delimited file format

For UTF-8 files with a header, CSV quoting and one delimiter, add the reviewed kind and separator to [source formats](../pipelines/common/source_formats.py). The kind doubles as its extension. The [fixture writer](../harness/fixtures.py) shares the separator declaration and serializes independently of the reader. Test hand-authored bytes alongside full acceptance, quoted fields, header order, preview and watched-file behavior. See [CSV and TSV tests](../tests/test_delimited.py).

### Add a source with different capture or decoding rules

1. Define the delivery boundary, encoding, retained representation and malformed-row diagnostics. Document the semantics in [sources](sources.md).
2. Implement the reader in `adapters/` and route the reviewed kind in [the adapter entry point](../adapters/__init__.py). Update contract validation and the source options. Reuse shared typing rules where appropriate.
3. Add independent fixture serialization in [fixtures](../harness/fixtures.py). Check live capture, preview and release validation wherever the new kind applies.
4. Test exact captured bytes or logical snapshots, replay, distinct equal-valued facts, key conflicts, malformed input and interruption. Run verification and delivery through a fresh project.

### Change the execution engine or worker

A warehouse change affects the [runtime](../pipelines/common/product_runtime.py), [layer definitions](../pipelines/common/product_layout.py), SQL validation, independent reads and publication reconciliation. Exercise each stage transaction, replay and interruption on the proposed engine. Preserve delivery identity, attempt identity and reconciliation in the trace. A coding runner can implement the [worker protocol](worker.md) through `--worker-command`.

## BigQuery deployment target

Watermark executes locally on DuckDB. BigQuery remains a proposed target. Its acceptance gate needs a development project, isolated synthetic fixtures and a real GoogleSQL execution path.

For that integration, dry-run eligible queries for early feedback. Provision permanent tables before transactions that change refined rows. Run DDL, transforms, checks, replay and a failed refined update. Compare analyst-visible results and record BigQuery job IDs with the candidate revision. See [Google’s CI guidance](https://docs.cloud.google.com/bigquery/docs/continuous-integration-of-data-in-bigquery), [transactions](https://docs.cloud.google.com/bigquery/docs/transactions) and [script dry runs](https://docs.cloud.google.com/bigquery/docs/multi-statement-queries#dry-run_a_multi-statement_query).
