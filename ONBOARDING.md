# Getting started with Watermark

Watermark helps you build data pipelines with a coding agent. You describe the report someone needs, work through examples with the agent, and approve a plan. The agent can write SQL. Watermark runs that SQL against examples with known answers before you put it to work on real data.

[Follow one equipment reading](docs/walkthrough.md) through the Python calls, SQL tables and logs.

## Find your way around the console

![Watermark console with repository source at upper left, source and DuckDB inspectors at upper right, Airflow at lower left, and activity logs at lower right.](docs/watermark-console.png)

1. **Upper left · Repository source.** What did we tell the pipeline to do? Browse the checkout and workspace. Open the product contract for expected behavior, a layer’s SQL for the calculation, or its README for tests.
2. **Upper right · Source and DuckDB inspectors.** What arrived, and what can an analyst query now? The top inspector shows the selected source file or SQLite table. The bottom inspector shows tables in the local DuckDB warehouse. Choose the same product in both inspectors to compare them.
3. **Lower left · Airflow.** Did the scheduled work actually run? Open the product’s raw, trusted or refined DAG, choose a run, and inspect its task attempts. The compact run history is another way to find a run.
4. **Lower right · Activity logs.** Which operation passed or failed, and what did it measure? Pin a delivery, expand its layer and attempt, and look for the rule, row count and commit outcome. Switch to coding jobs when investigating a build.

For a wrong returns total, start with the refined row in the upper right. Pin the relevant delivery in Activity logs, follow its task attempt in Airflow, then open the rule in Repository source. The source inspector may already contain a later edit; use the delivery’s recorded batch and checkpoint when reconstructing that particular run.

## From a conversation to a pipeline

1. **Describe the result.** Give the agent a few source rows and a question an analyst needs answered. Ask it to use the [pipeline intake skill](.agents/skills/pipeline-intake/SKILL.md). A skill is a written procedure the agent follows. This one asks about duplicates, corrections, missing inputs and what one output row means.
2. **Review the agreement.** The agent drafts a plan and a **contract**. The contract is a YAML file with input fields, row identifiers, expected output and worked examples. Correct an example if its numbers are wrong. Confirm the plan is accurate, then separately authorize implementation. [Contract authoring guide](docs/contracts.md)
3. **Build and check.** The **controller** keeps track of the build. It takes a snapshot of the proposed code and hands it to the **harness**. Think of the harness as an examiner with an answer key. It runs the pipeline in a disposable database, compares actual rows with expected rows, then checks things like replay and recovery. The verdict comes from code and data, independently of the agent’s opinion. [Controller](controller/runner.py) · [Acceptance harness](harness/acceptance.py)
4. **Apply the passing version.** If the SQL needs repair, the controller can ask a coding worker to propose an edit and rerun the checks. If it already passes, no worker call is necessary. Applying a build makes sure the workspace contains the exact SQL that passed. If the files already match, it records acceptance and installation without rewriting them. [Worker protocol](docs/worker.md)

## Watermark in three views

### 1. System view · Where does the data live?

Building a pipeline creates its instructions. Running a delivery applies those instructions to a particular input. A delivery can run locally through the CLI or as a scheduled Airflow job.

```mermaid
flowchart TD
    S["CSV · SQLite · captured Pub/Sub"] --> A["Adapter reads the source"]
    F["Airflow starts each scheduled stage"] --> W["Watermark runs the verified SQL"]
    A --> W
    W --> D[("DuckDB: raw → trusted → refined")]
    D --> R["Analyst reads the refined table"]
```

An **adapter** handles the details of talking to a particular system. For example, a SQLite reader opens a table and a CSV reader decodes a file. This lets the rest of the pipeline work with typed rows. DuckDB is the local database that executes the SQL and stores the results. [Source adapters](adapters/README.md) · [DuckDB adapter](adapters/duckdb_analytics.py)

### 2. Process view · Who runs one hourly delivery?

```mermaid
sequenceDiagram
    participant A as Airflow
    participant W as Watermark
    participant D as DuckDB
    A->>W: Start the hourly raw layer
    W->>W: Freeze SQLite changes
    W->>D: Check and commit the raw layer
    W-->>A: Return delivery token
    A->>W: Start the trusted layer with token
    W->>D: Check winning lines
    alt Trusted commits
        W-->>A: Return same token
        A->>W: Start the refined layer
        W->>D: Reconcile totals and commit
    else Trusted fails
        W-->>A: Mark attempt failed
        Note over A,W: Retry under policy. Refined waits.
    end
```

**Raw** captures what arrived. **Trusted** decides which observations count, using the identity and correction rules in the contract. **Refined** produces the rows analysts query. Each layer owns its schema, transformation and checks. A failed check rolls back that layer. If refined fails, the previous committed report stays visible. [Layer layout](docs/contracts.md#find-and-edit-a-version-2-product) · [Runtime and check loop](pipelines/common/README.md)

The **DAG factory** is a Python function that constructs an Airflow workflow. Each product layer has a small entry file that calls it. Loading that file registers the tasks. Later, when raw’s scheduled interval ends, a worker runs the raw task. After a successful commit, a trigger hands the delivery token to trusted, then trusted does the same for refined. The token identifies the original delivery so a retry processes the intended batch. [DAG factory](pipelines/common/product_dags.py) · [Release and delivery binding](pipelines/common/release.py)

### 3. Harness view · What proves a build works?

The same layer code runs here against disposable data. The harness controls the inputs and the expected answers. For store returns, a correction should produce three Downtown kettles; feeding it an old revision again must still produce three.

```mermaid
flowchart TD
    Start["Controller submits candidate and contract"] --> Static["Check SQL standards and dependencies"]
    Static --> Trial["Run example deliveries in disposable DuckDB"]
    Trial --> Rows["Compare raw, trusted and refined rows"]
    Rows --> Replay["Replay and reorder using the saved seed"]
    Replay --> Reject["Test named rejections and recovery"]
    Reject --> Pass["All checks pass: return passing receipt"]
```

**What makes the verdict repeatable?** The raw comparison counts every input occurrence. Trusted winners are calculated independently of the candidate SQL. Refined rows are compared with the exact answers in the approved contract. A rejection case must fail at its specified layer and rule, and the prior report must survive. The verifier also interrupts a publication and tests recovery. The seed reproduces the replay variations.

**Who acts on failure?** At the first failed gate, the harness returns its evidence. During a build, the controller can send that evidence to the coding worker and verify a revised candidate. Running `verify` yourself returns the verdict directly. [Verification loop](harness/acceptance.py) · [Controller decision](controller/runner.py) · [Run the passing and failing examples yourself](#test-a-quality-check-yourself)

## How an agent adds a pipeline

The agent uses the [intake skill](.agents/skills/pipeline-intake/SKILL.md) to turn your reporting question into a plan and examples. You review the examples and authorize the build. From then on the agent uses the same commands you can run yourself. Run them from the checkout root after following [setup](docs/setup.md) and [developer tool installation](docs/verification.md#set-up-the-development-checks).

**Create the files.** The following command registers the approved contract in a fresh workspace. Use the returns example to try it.

```sh
work=$(mktemp -d)
./pipe --workspace "$work" create store_returns --contract demo/store_returns/contracts/store_returns/contract.yaml
```

Look under `$work` for these files:

- `contracts/store_returns/contract.yaml` holds the approved inputs, keys, correction policy and expected results.
- `pipelines/manifests/store_returns.yaml` points to the raw, trusted and refined layer definitions.
- Inside each `pipelines/<layer>/store_returns/`, `layer.yaml` describes the input, output schema and schedule. `dag.py` defines the Airflow task graph, `ddl.sql` defines the table, and `checks.sql` holds its base SQL check. The layer README maps the files.
- The factory supplies raw’s `transform.sql`. Trusted and refined transforms can be authored in advance or proposed by the coding worker during a build. The adjacent `checks/` directory holds any additional SQL rules the product author registers.

**Generate the basic checks.** When the agent runs `create`, Watermark automatically writes a base `checks.sql` beside each layer’s `transform.sql`, using the declared schema and keys. For example, a required quantity produces a check for rows where quantity is null. See the [generated raw checks.sql](demo/store_returns/pipelines/raw/store_returns/checks.sql). Change the metadata to change the generated rules. Put your own SQL in the layer’s `checks/` folder. Trusted and refined base SQL also checks for duplicate keys at their respective grains. At runtime Watermark compares column order and types against the schema and reports required-value failures by column. These rules follow from the metadata, so the agent can reproduce them without asking a model to invent SQL. [SQL generator](pipelines/common/product_layout.py) · [Runtime checks](pipelines/common/product_runtime.py)

**Author the business checks.** A well-typed, unique row can still contain the wrong total. For returns, the product author supplied a query comparing refined units with the sum of trusted line quantities. The agent registers that query by name under `custom_checks` in the layer YAML. Each query returns violations; zero rows passes. Registration from the contract alone does not copy a demo’s custom SQL. [Returns layer configuration](demo/store_returns/pipelines/refined/store_returns/layer.yaml) · [Reconciliation SQL](demo/store_returns/pipelines/refined/store_returns/checks/reconcile_returned_units.sql)

**Check correctness.** The agent uses `check` for file, schema and SQL diagnostics, `build` for the controller’s verification and repair loop, and `verify` to exercise the candidate independently. The harness compares raw rows including repeats, computes the expected trusted winners independently, and compares refined rows with the owner-approved examples. For a rejection case it checks the exact stage and rule and confirms the previous report survived. A fixed seed lets you repeat the replay scenarios. [Acceptance harness](harness/acceptance.py) · [Expected rows and rejections](demo/store_returns/contracts/store_returns/contract.yaml)

Once your layer files and custom rules are ready, use the original workspace for the build. Keep the job ID from its output so you can inspect a failure or resume a clarification.

```sh
./pipe --workspace "$work" build store_returns --contract demo/store_returns/contracts/store_returns/contract.yaml
```

### Test a quality check yourself

Use the fully authored demo for this exercise. Copy it so you can change SQL without touching the scheduled product.

```sh
trial=$(mktemp -d)
cp -R demo/store_returns/. "$trial/"
./pipe --workspace "$trial" check store_returns
./pipe --workspace "$trial" verify store_returns --seed 42
```

The clean verifier report should say `"passed": true`. Find the check mentioning `raw.schema_required_quantity`: that test passed because Watermark rejected a missing quantity at the correct layer and kept the prior publication.

Now open `$trial/pipelines/refined/store_returns/transform.sql`. Inside the cast, change `SUM(quantity)` to `SUM(quantity) + 1`. The output still has the right columns and types, but every nonempty group is one unit too high. Rerun the same verifier command. Expect `"passed": false` and an error naming `reconcile_returned_units`. Restore the file and rerun to see it go green again:

```sh
cp demo/store_returns/pipelines/refined/store_returns/transform.sql "$trial/pipelines/refined/store_returns/transform.sql"
./pipe --workspace "$trial" verify store_returns --seed 42
```

A successful local build gives you a verified workspace. To schedule a product, also provision its source and promote the verified package into the Airflow environment. Follow the [worked installer](demo/install.py) and [returns bootstrap](demo/store_returns/setup.py) for those steps.

## Where do I make a change?

- **One product’s business rule:** change its contract example, then the relevant layer’s SQL or YAML. A required column gets a generated check. For additional rules, register a named SQL query that returns violating rows. Zero rows passes. [Layer configuration](docs/contracts.md)
- **Shared scheduling behavior:** follow a retry setting from [YAML validation and DAG generation](pipelines/common/product_layout.py) through [installation](pipelines/common/release.py) to the [factory that gives it to Airflow](pipelines/common/product_dags.py). To extend it, define what omission means, pass the value through all three places, and test both a layer that opts in and one that keeps the default. The [scheduling tests](tests/test_product_schedule.py) demonstrate this with a real installed override.
- **A new source format:** add the reader and wire it into [source selection](adapters/__init__.py), the [contract validator](harness/contracts.py) and the harness that [writes representative test inputs](harness/acceptance.py). Exercise decoding, invalid inputs and replay through [a real delivery test](tests/test_runtime_generic.py).
- **A missed deadline or a failing run:** use the console’s Activity logs to select the delivery, layer and attempt. Look for the failed operation and its observed value. The [alerting guide](docs/alerts.md) covers notification destinations. The [diagnostics skill](.agents/skills/pipeline-diagnostics/SKILL.md) shows an agent how to investigate.

For a tour by directory, use the [repository map](README.md#directory-map). For implementation boundaries, use the [architecture guide](docs/architecture.md).

## Worked example: a clerk corrects a kettle return

Downtown starts with two kettle returns, one unit each. A clerk corrects the first line to two units. **The next report should show three Downtown kettle units.** Replaying yesterday’s export should leave it at three.

**During development**, the [returns contract](demo/store_returns/contracts/store_returns/contract.yaml) records that expectation. In the original build, the repo agent had already written the trusted and refined SQL. The controller’s first candidate passed. It recorded the matching files as installed and used zero coding-worker attempts.

**Follow one correction.** Before this hour, returns 101 and 102 each contribute one Downtown kettle. The clerk corrects line 1 of return 101. Return 102 stays as it was.

```mermaid
flowchart TD
    C["Return 101: 1 kettle becomes 2"]
    C --> R["Raw captures the newer revision"]
    R --> T["Trusted keeps 2 for return 101"]
    U["Return 102 still contributes 1"] --> F
    T --> F["Refined totals the winning lines: 2 + 1"]
    F --> Q{"Does the report match the trusted sum?"}
    Q -->|Yes| P["Commit: Downtown shows 3"]
    Q -->|No| B["Roll back: Downtown stays at 2"]
```

Counting both revisions of return 101 would give three units on that line and four in total. The trusted-layer test catches that error. The refined reconciliation answers a separate question: did the report correctly add the lines trusted handed it? Replaying the older revision should still leave Downtown at three.

Open the [raw guide](demo/store_returns/pipelines/raw/store_returns/README.md) to see how to test a missing quantity, the [trusted guide](demo/store_returns/pipelines/trusted/store_returns/README.md) to test a correction or conflicting revision, and the [refined guide](demo/store_returns/pipelines/refined/store_returns/README.md) to test the final total. For the source edits themselves, use the [disposable SQLite walkthrough](demo/store_returns/README.md).

**Try it yourself.** These commands answer different questions:

```sh
# Does the product produce the agreed results on disposable inputs?
./pipe --workspace demo/store_returns verify store_returns --seed 42

# Does the shared quality-check mechanism handle passing and failing rules?
.venv/bin/python -m unittest discover -s tests -p test_layer_quality_rules.py -v

# Did the installed Airflow delivery reach DuckDB? Requires a running environment.
./watermark verify store_returns
```

The first command tests the correction scenario. The last one reports the actual installed delivery, whose source may still contain the original quantities. In the console, choose the returns SQLite source above the DuckDB inspector, then select the refined returns table to compare input with output.

## FAQs

1. **What should I try first to see whether my checkout works?** Start the console with `./watermark up`, then run `./watermark verify store_returns`. It follows a real scheduled delivery through all three layers and checks its warehouse evidence. To explore the business rules on disposable inputs, use the separate product verifier in the worked example above. [Setup guide](docs/setup.md)

2. **Why can I see demo data while my new workspace lists zero products?** Startup provisions the demo workspace. A directory you select with `./pipe --workspace DIR` has its own registered products. Use the same directory for create, build, status and verify. [Checkout and workspace layout](README.md#what-a-build-creates)

3. **Should I change the contract, the SQL, or shared code?** If the expected answer changes, review the contract and update a worked example first. If the agreed answer is right but the rows are wrong, fix the affected product layer. If several products need a new capability, follow the shared configuration through validation, installation and execution. [Architecture and extension guide](docs/architecture.md)

4. **Where do I put a new quality rule, and how do I know it catches anything?** Declare required fields in the layer schema. For a business rule, register a named SQL file under that layer’s checks directory. Try a passing batch and a deliberate violation in a disposable copy. Require the intended rule to fail. [Hands-on exercise](#test-a-quality-check-yourself)

5. **I edited SQL and the console refreshed. Is the hourly job running that change?** The source pane shows the edited file immediately. The scheduler uses a verified release. Verify and promote the revised product, then check the release bound to the new delivery. A retry keeps its original binding. [Scheduled release code](pipelines/common/release.py)

6. **I see a failed build. Which ID do I need?** Use the build job ID and original workspace with `./pipe --workspace DIR status JOB`. Read the verifier receipt for the failed attempt. If the job asks a business question, record the agreed answer with `resume`. A delivery ID instead identifies a batch processed by the runtime. [Build recovery](docs/operations.md#6-recover-a-build)

7. **Raw passed. Why hasn’t refined run?** Check trusted for that same delivery in Airflow. A failure or pending retry there holds the handoff. Expand trusted in Activity logs to see which operation failed before changing downstream SQL. [Shared DAG factory](pipelines/common/product_dags.py)

8. **The job stopped halfway. Did analysts see new rows?** Check the delivery against its original DuckDB database. A matching transaction marker confirms publication even if the final log message is missing. If the warehouse is unavailable, the outcome remains unconfirmed until it can be inspected. [Publication evidence](docs/operations.md#5-investigate-an-unexpected-result)

9. **Did an empty hourly poll mean the source broke?** For incremental returns, inspect the poll status, checkpoint and backlog with `./pipe --workspace DIR feed-status store_returns --database PATH`. A successful empty poll means no new committed changes were available. A source error or expired checkpoint needs investigation. [Returns recovery guide](demo/store_returns/README.md#source-obligations-and-recovery)

10. **Can the build pass without the coding worker doing anything?** Yes. The controller first verifies the supplied candidate. When existing SQL passes, the controller can apply it immediately. A coding worker is useful when the candidate needs a repair. [Controller and worker responsibilities](docs/worker.md)

11. **Does passing locally prove the product will behave the same on BigQuery?** The local receipt covers the candidate on DuckDB with the tested inputs. BigQuery has its own SQL, transaction and performance behavior. Review the deployment boundary and test the actual target separately. [BigQuery deployment target](docs/architecture.md#bigquery-deployment-target)
