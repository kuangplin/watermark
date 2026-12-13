# Getting started with Watermark

For a complete local install, run `./watermark setup` from the checkout root. See [what it verifies](docs/setup.md#complete-local-setup).

A facilities manager needs the peak temperature and number of readings at each site. Two sensors both report 12 °C. Should they count once or twice? **Twice, if the reading IDs differ.** A retransmission of the same ID counts once. That decision is the beginning of a pipeline.

In this guide you will produce the report, check its actual rows, reject bad data, and follow a correction from a store database into a second report. The examples use synthetic data. You can complete them on a laptop without Docker, an AI service or a cloud account.

| I want to… | Start here |
|---|---|
| Build my first pipeline | [Run the sensor report](#run-the-sensor-report) |
| Adapt it for my team | [Decide what a row means](#decide-what-a-row-means) and [add a rule](#add-a-rule-and-see-it-fail) |
| See how a correction reaches a reader | [Follow a store return](#follow-a-store-return) |
| Schedule the project or explore the bundled demos | [Open the Console](#open-the-console) |
| Understand a failed run | [Diagnose and recover](#diagnose-and-recover) |
| Review or extend the code | [Follow the code](#follow-the-code) and the [architecture guide](docs/architecture.md) |

## Run the sensor report

Start in the Watermark checkout on macOS or Linux. Use Python 3.12 for parity with CI. If the checkout already has its host dependencies, skip the first two commands. Keep this terminal open throughout the exercises.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
repo="$PWD"
export PATH="$repo:$PATH"
work=$(mktemp -d)
cd "$work"
```

The checkout contains the framework. The empty directory is **your project**. Keep the path printed by `pwd` if you want to revisit it. In a team, use a permanent project directory under version control.

<!-- onboarding: first-run -->
```sh
watermark init
watermark create sensors
watermark build sensors
watermark verify sensors
watermark deploy sensors
watermark run sensors --run-id first_readings
watermark verify sensors --env local
watermark status sensors
```

| Command | What you should now have |
|---|---|
| `init` | A project marker called `watermark.yaml` and a Git ignore rule for private state. |
| `create` | An editable `pipelines/sensors/` folder with example inputs, tests and two SQL queries. |
| `build` | A generated workspace and static checks of your definitions and SQL. |
| `verify` | Evidence that the candidate passes the approved examples on disposable data. |
| `deploy` | A verified, active package for new runs. Its full SHA-256 identifies the release. |
| `run` | One delivery using that release. The command prints the warehouse path. |
| `verify … --env local` | A fresh read of **two rows** matching the active release and your current package. |
| `status` | Separate answers to what is deployed, what readers see and whether your working files have changed. |

Read the data yourself from the same project directory. Close the connection before the next delivery.

```sh
"$repo/.venv/bin/python" - <<'PY'
import duckdb

with duckdb.connect(".watermark/local/products/warehouse.duckdb", read_only=True) as db:
    for layer in ("raw", "trusted", "refined"):
        print(layer, db.execute(f"SELECT * FROM {layer}_sensors ORDER BY 1").fetchall())
PY
```

| site | reading_count | peak_temp |
|---|---:|---:|
| north | 2 | 12 |
| south | 1 | -1 |

**Raw** records the three observations from `input.csv`. **Trusted** keeps one fact per reading ID. **Refined** groups the facts by site for analysts. The negative peak is useful evidence that the calculation works below zero.

Repeat `watermark run sensors --run-id first_readings` to retry the same delivery. Then try `watermark run sensors --run-id second_readings`. A new delivery of this fixed CSV appends another three raw observations. Trusted still has three facts and refined still has two rows. Query again to check.

## Decide what a row means

Before writing your own SQL, fill out this short brief with the report owner. Keep the decisions in the pipeline README, declaration and test cases. The [intake guide](.agents/skills/pipeline-intake/SKILL.md) walks an agent through the same conversation and separates agreement on the plan from permission to build it.

| Decision | Example for sensors |
|---|---|
| Who uses it and what will they decide? | Facilities reviews daily peaks to investigate overheating. |
| What does one source row mean? | A reading in degrees Celsius. The ID is immutable. Distinct readings may have the same value. |
| How do duplicates, late records and corrections work? | Repeat IDs with the same values count once. Conflicting values need a documented policy. A cooler late reading must leave the peak intact. |
| What does one output row mean? | One site across the retained history. A daily schedule alone does not group results by day. |
| What proves the result? | Give exact input deliveries and expected rows. Include a failure with its expected rule and stage. |
| Who responds when it is late or wrong? | Record an owner, criticality, time zone, deadline and response procedure. Review each input and output column for sensitive data. |

### Files you own

```text
watermark.yaml                       project settings and input byte limit
pipelines/sensors/
  README.md                          report purpose, owner and operating notes
  pipeline.yaml                      schema, keys, source, schedule and stage settings
  input.csv                          fixed synthetic input for this example
  tests/examples.yaml                sequences of deliveries and expected reports
  tests/rejections.yaml              invalid deliveries and the named rules that must fail
  raw/checks/                        SQL checks on the incoming batch
  trusted/transform.sql              resolve identity and corrections
  trusted/checks/                    SQL checks on the selected facts
  refined/transform.sql              compute the report
  refined/checks/                    SQL checks on output keys, counts and totals
```

Project settings use version 1. The [pipeline contract](docs/contracts.md) uses version 2. The project compiler combines the declaration, tests and SQL into `.watermark/build/NAME/REVISION/`. Inspect the generated contract, layer metadata, DDL and DAGs there. Make changes in the author folder. Keep `.watermark/` private because it can hold source bytes, reports and job history. Only commit approved sample inputs.

Use `watermark create NAME` to start another CSV pipeline. Use `--template store_returns` for an incremental SQLite example. The [project reference](docs/projects.md#what-you-edit) explains watched files, stage settings and the default 64 MiB limit on fixed snapshots and replay history. The [source guide](docs/sources.md) covers encoding, keys and change feeds.

## Add a rule and see it fail

Suppose reports must never contain a blank site. First replace the contents of `pipelines/sensors/tests/rejections.yaml` with this case.

<!-- onboarding: rejection -->
```yaml
- name: reject blank sites
  baseline: peak can arrive before cooler reading
  delivery: [[r6, "   ", 18]]
  stage: raw
  check: site_required
```

Run `watermark verify sensors`. Expect a failure naming `site_required`. The baseline names an existing successful case in `tests/examples.yaml`. It gives the verifier a previous report to protect. Now create `pipelines/sensors/raw/checks/site_required.sql`. The filename supplies the rule name. A check selects violations, so zero returned rows means success.

<!-- onboarding: rule -->
```sql
-- Reject missing sites.
SELECT reading_id
FROM raw_sensors
WHERE TRIM(site) = '';
```

```sh
watermark build sensors
watermark verify sensors
watermark deploy sensors --dry-run
watermark deploy sensors
watermark run sensors --run-id with_site_rule
watermark verify sensors --env local
```

The harness requires this specific raw rule to catch the bad row and checks that the previous report survives. The real input still contains three valid readings. The new release takes effect on the new run. A dry run previews the ID and compatibility. Activation independently verifies the captured package.

If you use a coding worker, select it explicitly with `watermark build sensors --worker-command '["/absolute/path/to/worker"]'`. Keep expected answers fixed during repair. Repeat the command with `--answer TEXT` for a pending question. A new build after a blocked or completed job starts a fresh attempt. Review which SQL and diagnostics a [worker](docs/worker.md) may receive before enabling one.

## Follow a store return

Run this exercise once in the same fresh project. A store tracks returned items by store, return number and line number. Two Downtown customers each return one kettle. The clerk discovers that the first customer actually returned six. Adding the new quantity to both original ones would produce eight. Replacing just the corrected line should produce **seven**.

```sh
watermark create store_returns
watermark build store_returns
watermark verify store_returns
watermark deploy store_returns
watermark run store_returns --run-id opening
watermark verify store_returns --env local
watermark status store_returns
```

The scaffold creates a local SQLite source. Four changes produce three groups. Look for **Captured 4 · Published 4 · Confirmed 4**. Each number is a position in the source change log. It tells you how far that part of the pipeline has progressed.

Update the synthetic producer. Its [trigger](demo/store_returns/source.sql) records the new version in the outbox, a table of changes maintained in the same transaction as the business update. The producer also exposes its own current totals.

```sh
"$repo/.venv/bin/python" - <<'PY'
import sqlite3

with sqlite3.connect(".watermark/local/sources/store_returns.sqlite") as source:
    source.execute("""UPDATE return_lines
                      SET quantity=6, revision=revision+1, updated_at=updated_at+1
                      WHERE store='Downtown' AND return_id=101 AND line_no=1""")
    print(source.execute("SELECT * FROM return_totals ORDER BY store, product").fetchall())
PY
watermark run store_returns --run-id correction
watermark verify store_returns --env local
watermark status store_returns
"$repo/.venv/bin/python" - <<'PY'
import duckdb

with duckdb.connect(".watermark/local/products/warehouse.duckdb", read_only=True) as db:
    print(db.execute("SELECT * FROM refined_store_returns ORDER BY store, product").fetchall())
PY
```

Compare the two printed lists. Both should have Downtown kettle **7**, Downtown toaster **1** and Uptown kettle **1**. All three checkpoints should now be **5**.

| Step | What the correction proves |
|---|---|
| Source to raw | The next poll captures change 5 and the producer's expected totals together. All five observations remain available for audit. |
| Raw to trusted | The newer version wins for Downtown 101 line 1. There are still four current lines. Uptown 101 is a separate return. |
| Trusted to refined | Three groups reconcile to the facts and the producer's totals. A failed check rolls back that stage. |
| Publication to reader | Watermark opens a fresh connection and checks the committed report. If the capture checkpoint moves ahead, the visible report can still be old. |

**How long did a reader wait?** The scheduled example polls hourly and allows 900 seconds after the interval ends. A change arriving just after a poll may wait almost an hour before capture. Check `watermark status store_returns --json` for available feed timing fields. `capture_to_read_seconds` starts at capture. `oldest_change_to_read_seconds`, when present, starts with the recorded source change. Neither measures a dashboard cache. A manual project run does not satisfy a scheduled deadline.

## Open the Console

There are two separate ways to use the local Airflow image. Use a trusted local machine and synthetic data. Airflow grants local admin access without a sign-in. The [setup guide](docs/setup.md) covers Docker installation, ports, upgrades and recovery.

**Explore the bundled demos.** From the checkout run the following commands. On Apple Silicon without Docker, run `./scripts/install-runtime` first.

```sh
cd "$repo"
./watermark up
./watermark verify
./watermark verify store_returns
```

The [demo Console](http://127.0.0.1:58175/watermark) shows equipment and store returns in a Docker volume. The proof commands follow scheduled runs to warehouse commits. Stop the demo with `./watermark stop` when you are done.

**Schedule your project.** After the image is built, run the following in the same shell. Keep the service in the foreground.

```sh
cd "$work"
watermark serve
```

Open the [project Console](http://127.0.0.1:58176/watermark). Its Airflow port is 8081. It uses the deployed releases and warehouse in this project. Wait for raw, trusted and refined to finish. Stop with Ctrl-C before resuming the local exercises. Restart after a deployment to refresh the source browser.

![Watermark Console showing source files, source and warehouse inspectors, Airflow, and activity](docs/watermark-console.png)

| Pane | What to look at first |
|---|---|
| Upper left · Files | Find the declaration, expected answers and SQL for the product you selected. |
| Upper right · Data | Compare the source with raw, trusted and refined. Choose the same product in both inspectors. |
| Lower left · Airflow | Start at the raw run. Follow the triggered trusted and refined runs for that delivery. |
| Lower right · Activity | Read the first failed check, its layer and the attempt. Compare the visible report with the latest capture. |

## Diagnose and recover

Run these commands from the project. Add `--env staging` or `--env production` when investigating another target. Use `--json` for a full record in a terminal. Pipelines and redirected commands emit JSON automatically.

```sh
watermark status sensors --json
watermark logs sensors
watermark verify sensors --env local
```

| Symptom | Next action |
|---|---|
| The launcher cannot find Python or the project | Check `command -v watermark`, the checkout's `.venv` and your current directory. The nearest parent containing `watermark.yaml` selects the project. |
| The generated folder is missing or damaged | Check the author files first. Move only the affected generated revision aside, then rebuild and verify. Preserve the environment and warehouse. |
| Verification fails on an example | Compare the first wrong row or named rule with the agreed result. Fix the query or ask the owner about ambiguous meaning. A changed requirement needs new approval. |
| The active release differs from the visible one | Deploy selects code for future runs. Check the most recent delivery and let a new run publish before verifying that environment. |
| A capture failed or a late raw retry changed history | The old report may remain readable. Resolve the failure and deliver a fresh generation containing the missing facts. Confirm it before promotion. |
| A run stopped after a write | Check status and the publication marker. Retry the same raw run key with its original interval. A corrected source requires a new run key once the earlier input has been frozen. |
| A reader reports a lock or unknown publication | Let the writer finish, close open connections and verify again. Treat missing confirmation as unresolved. Check [operations](docs/operations.md) before intervening. |

**Use the right identifier.** For a manual retry use `watermark run sensors --run-id first_readings`. For a watched input repeat its original `--interval-end` with a timezone offset. To filter logs use `watermark logs sensors --run UUID` with the warehouse run UUID in `latest.run` or `report.run` from status. [Trace the identifiers](docs/architecture.md#trace-the-revision-across-components) when following an Airflow handoff.

**Reproduce yesterday's result.** After the two returns deliveries, try `watermark backfill store_returns --from 1 --to 2`. Inspect the separate DuckDB path it prints. Replay rebuilds the required raw history with the original releases. A missing generation, damaged payload or unreproducible raw snapshot stops the replay. The live report and source checkpoint stay in place.

**Undo a code change.** After deploying two distinct sensor releases, preview `watermark rollback sensors --dry-run`. Run `watermark rollback sensors` to reactivate the previous release. Existing deliveries keep their bindings. Run with a new key to publish. If the author files still describe the newer version, restore the matching version from source control before checking it with `verify sensors --env local`. Rollback preserves history and checkpoints.

### Rehearse a promotion

The `local`, `staging` and `production` names select separate folders on one machine. They share your OS identity. Use the [promotion checklist](docs/projects.md#promote-an-exact-release) to provision the source, verify the active staging report and approve its exact SHA-256. The production check also requires an owner, a deadline, reviewed non-PII columns and no open staging incident. An approval string alone cannot prove who reviewed a change. A managed rollout needs independent access controls, review, backups, retention, monitoring and target-specific tests.

## Follow the code

Start with the [system](docs/architecture.md#system-architecture), [process](docs/architecture.md#process-architecture) and [data](docs/architecture.md#data-architecture) views. Then put a breakpoint in the first function below that answers your question.

| Question | Entry point | Evidence to inspect |
|---|---|---|
| Which command ran? | [`dispatch`](watermark_project/__main__.py) | Command arguments and selected environment |
| How did one folder become a product? | [`compile_plan`](watermark_project/project.py) | Generated declaration, checks, transforms and revision |
| What makes a build acceptable? | [Acceptance harness](harness/acceptance.py) and [worker controller](controller/runner.py) | Expected rows, rejections, replay, interruption tests and receipt |
| What changed at deployment? | [`deploy`](watermark_project/operations.py) and [release sequence](docs/architecture.md#release-sequence) | Retained manifest and active release ID |
| Which input and query produced these rows? | [`run_product`](pipelines/common/release.py), [`run_stage`](pipelines/common/product_runtime.py) and [delivery sequence](docs/architecture.md#delivery-sequence) | Pinned input, stage receipt and publication marker |
| Can a reader trust this report now? | [`product_health`](pipelines/common/health.py) and [`confirm`](watermark_project/operations.py) | Latest generation, visible report, read confirmation and open incidents |

Keep a team-specific rule in its pipeline folder. For a new file format, implement decoding at the [adapter boundary](adapters/README.md) and add independent fixture and real-input tests. For a new engine or worker, follow the [extension guide](docs/architecture.md#extend-the-factory-at-the-smallest-relevant-boundary). The [verification guide](docs/verification.md) lists the checks to run before submitting changes.

The lower-level `./pipe --workspace DIR` commands operate directly on a registered contract and its layer files. Use the [workspace runbook](docs/operations.md) for an existing installation, a background build job, or an explicitly selected upstream snapshot. For a new project, stay with `watermark` and the single author folder.
