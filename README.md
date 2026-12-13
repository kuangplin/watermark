# Watermark

## Ask a coding agent to set everything up

Copy this into your agent.

> Clone https://github.com/kuangplin/watermark or use my existing checkout. Read AGENTS.md and run the full local setup. Verify the live retail data, graph, MCP tools and scheduled deliveries. Leave the services running and give me the URLs, verification results and stop commands. Preserve my other projects and Docker settings.

From the repository root the same command is `./watermark setup`. It installs the local tools, builds the examples and starts Graph Lab, Console and Airflow. Use `./watermark setup lab` for live retail analytics without Docker or `./watermark setup sample` for the quickest walkthrough. See [prerequisites and recovery](docs/setup.md#complete-local-setup).

**[Graph Lab retail workshop](graph-lab/README.md)** teaches migration from legacy reports to 28 Watermark products, 39 metrics and an Ontop virtual graph. [Run the sample](graph-lab/README.md#start-from-a-terminal) without Java, then [build live releases](graph-lab/meridian/README.md#build-the-complete-live-project) from this checkout.

Explore [semantic products and Ontop](docs/semantic.md) with the local store returns example or [adopt an existing DuckDB source](docs/semantic.md#adopt-an-existing-warehouse) and compile several metrics together.

Start with the [hands-on onboarding guide](ONBOARDING.md) or the [project command reference](docs/projects.md). Describe the report, give examples with known answers, then write the two queries that turn raw observations into trusted facts and a refined report. Watermark generates the plumbing and checks the results before a release can run.

After [installing the host tools](docs/operations.md#1-set-up-a-clean-checkout), try the entire workflow with synthetic data.

```sh
export PATH="$PWD:$PATH"
cd "$(mktemp -d)"
watermark create store_returns
watermark build store_returns
watermark verify store_returns
watermark deploy store_returns
watermark run store_returns
watermark verify store_returns --env local
watermark status store_returns
```

`watermark create` initializes a missing project. The report should have three rows with four source changes captured, published and read back. Add a different pipeline with `watermark create sensors`. Both use the same [release code](pipelines/common/release.py) and [acceptance suite](harness/acceptance.py).

**Reading the code?** [Follow one equipment reading](docs/walkthrough.md) from CSV to a published report. Run the example twice, introduce a conflicting value and see exactly where Watermark stops.

- **Build and verify** expand the author folder, check SQL and test agreed results in disposable databases. Start at [the project commands](watermark_project/__main__.py).
- **Deploy and run** select a release, bind its input and publish checked rows. Follow [the release and delivery sequences](docs/architecture.md#release-sequence).
- **Operate** by comparing the visible report with the latest capture. See the [Console walkthrough](ONBOARDING.md#open-the-console) and [recovery guide](ONBOARDING.md#diagnose-and-recover).

## Start Watermark from a fresh clone

From the checkout root on an Apple Silicon Mac:

```sh
./scripts/install-runtime
./watermark up
./watermark verify
```

With a local Docker Engine already running on Linux, skip the Mac installer. Startup opens a four-pane browser workspace with repository source, DuckDB, Airflow and activity logs. The local Airflow UI opens with admin access and no sign-in. Verification follows a real scheduled task through its DuckDB commit. Use `./watermark sleep` to release the dedicated VM's memory. For supported hosts, exact versions, ports and recovery, see the [setup guide](docs/setup.md) and [version manifest](environment/versions.env). Agents can use the [Watermark setup skill](.agents/skills/watermark-setup/SKILL.md).

The checkout contains the **factory**. The **workspace** selected with `./pipe --workspace DIR` contains the products you build. The explorer shows files from both, so an installed model can appear alongside the factory source even when it lives outside the checkout.

## Directory map

| Entry | Purpose |
|---|---|
| [.agents/](.agents/) | Procedures used by coding agents working in this repository. |
| [.github/](.github/) | GitHub Actions checks. |
| [.githooks/](.githooks/) | Git entry points for staged verification. |
| [adapters/](adapters/) | Source readers, warehouse access and coding-worker integrations. |
| [controller/](controller/) | Build jobs, candidate verification, repair and installation. |
| [graph-lab/](graph-lab/) | Self-contained retail lessons, app, fixtures and validation suite. |
| [demo/](demo/) | Runnable data products, input fixtures and scheduled delivery proofs. |
| [docs/](docs/) | Guides for authoring, operating and verifying Watermark. |
| [environment/](environment/) | Local runtime installation, container startup and Airflow configuration. |
| [harness/](harness/) | Contract validation, static checks, acceptance scenarios and run evidence. |
| [pipelines/](pipelines/) | Layer definitions and shared code for running data products. |
| [scripts/](scripts/) | Development checks, installation and formatting commands. |
| [tests/](tests/) | Framework regression tests and browser interaction tests. |
| [watermark_alerts/](watermark_alerts/) | Incident publication, persistent delivery and notification adapters. |
| [watermark_project/](watermark_project/) | Compile author folders, promote releases and replay delivery history. |
| [watermark_console/](watermark_console/) | Source browsing, data inspection and delivery observability. |
| [.gitignore](.gitignore) | Lists local environments, run artifacts and plans excluded from Git. |
| [.sqlfluff](.sqlfluff) | Defines SQL dialect, lint rules and formatting conventions. |
| [AGENTS.md](AGENTS.md) | Instructions for agents contributing to Watermark. |
| [mypy.ini](mypy.ini) | Configures the repository-wide Python type check. |
| [ONBOARDING.md](ONBOARDING.md) | A first delivery walkthrough and guide to extending Watermark. |
| [cli.py](cli.py) | Local pipeline factory entry point for operators and coding agents. |
| [package-lock.json](package-lock.json) | Locks the exact JavaScript tooling dependency graph. |
| [package.json](package.json) | Declares the JavaScript development tools. |
| [pipe](pipe) | Starts the pipeline CLI using the project interpreter. |
| [requirements-coverage.txt](requirements-coverage.txt) | Pins the Python coverage tool used locally and in CI. |
| [requirements-format-assets.txt](requirements-format-assets.txt) | Pins additional Python development tools for formatting. |
| [requirements-typecheck.txt](requirements-typecheck.txt) | Pins the development type checker and library stubs. |
| [requirements.txt](requirements.txt) | Pins Python packages required for pipeline execution. |
| [watermark](watermark) | Run pipeline commands and manage the local Watermark environment. |

## What a build creates

The remaining examples use the lower-level `./pipe` workspace commands. In a [project](docs/projects.md), Watermark generates this layout under `.watermark/build/` and leaves it available for inspection.

For a pipeline named `meters`, the product files in the workspace look like this after acceptance and installation:

```text
<workspace>/
├── contracts/meters/contract.yaml
└── pipelines/
    ├── manifests/meters.yaml               Product index across layers
    ├── raw/meters/                         Source capture and typed observations
    ├── trusted/meters/                     Immutable facts at the approved grain
    └── refined/meters/                     Analyst-facing results
```

Each layer directory contains `layer.yaml`, `dag.py`, `ddl.sql`, `transform.sql` and `checks.sql`.

The `./pipe create` command deterministically validates and registers the approved contract. The `build` command verifies the current SQL and can invoke a coding worker to write or repair the models using verifier feedback. It installs the SQL once the independent verifier accepts the candidate.

Start at the [equipment manifest](demo/equipment/pipelines/manifests/equipment.yaml) to see how a contract connects its DAG, table DDL, checks, and transformations. The index resolves layer metadata from the workspace. Each layer resolves its DAG, DDL, transformation and checks within its own directory. The factory captures raw data during delivery. The DuckDB file is created at the path supplied to `ingest`. To follow one build or delivery across these directories, see the [architecture walkthrough](docs/architecture.md).

## Build and use the equipment example

From the repository root, install the Python dependencies and make a fresh workspace. The default coding worker uses a signed-in `codex` CLI on `PATH` and sends the approved contract, examples, candidate SQL and failure details to its model service. You can select another [coding worker](docs/worker.md) at launch. Ingestion and independent verification run locally.

Use a Python interpreter compatible with the pinned DuckDB package. The tested Mac setup uses Python 3.9.6 for the factory. If the terminal defaults to Python 3.15, use `/usr/bin/python3 -m venv .venv` on this Mac for the first line below. DuckDB 1.3.2 has no prebuilt Python 3.15 wheel for Apple Silicon.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
work=$(mktemp -d)
./pipe --workspace "$work" list
./pipe --workspace "$work" build equipment --contract demo/equipment/contracts/equipment/contract.yaml
```

The build waits for the job and applies its SQL on acceptance. Keep the job ID from its output. The example publishes a count and peak temperature in °C per site. Ingest the equipment file twice to see how the approved key handles replay.

```sh
db="$work/equipment.duckdb"
./pipe --workspace "$work" ingest equipment demo/equipment/input.csv "$db"
./pipe --workspace "$work" ingest equipment demo/equipment/input.csv "$db"
.venv/bin/python - "$db" <<'PY'
import sys
from adapters.duckdb_analytics import connect

with connect(sys.argv[1], read_only=True) as db:
    print(db.sql('SELECT * FROM refined_equipment ORDER BY site').fetchall())
PY
./pipe --workspace "$work" runs equipment --database "$db"
```

After both deliveries, north still has two readings and a peak of 12. South has one reading and a peak of −1. Each `ingest` returns its own delivery ID. Use `logs equipment --database "$db" --run DELIVERY_ID` with the same `./pipe --workspace "$work"` prefix to see that delivery's stage events.

## Hourly store returns example

The [store returns walkthrough](demo/store_returns/README.md) uses a transactional SQLite change feed. Follow a correction through raw, trusted, and refined, then use `./watermark verify store_returns` to trace a scheduled delivery through its DuckDB commit.

## Build your own pipeline

Choose the source adapter and table if applicable, define the input and output keys, then give the expected rows for representative deliveries. Start with the [contract format](docs/contracts.md). The [intake skill](.agents/skills/pipeline-intake/SKILL.md) guides a conversation agent through ambiguous business decisions. `demo/` contains optional worked contracts and data.

Use `./pipe --workspace DIR build NAME --contract FILE` for the complete flow. To run in the background and control when the verified SQL is applied, use the commands below. Replace `NAME`, `FILE`, and `JOB` with your contract ID, contract path, and the ID returned by `run`.

```sh
./pipe --workspace "$work" create NAME --contract FILE
./pipe --workspace "$work" run NAME --budget 2
./pipe --workspace "$work" status JOB
./pipe --workspace "$work" apply JOB
```

The budget counts model turns. Apply after `status` reports `accepted`. A `needs_input` job shows the question to take to the owner. Use `resume JOB --answer 'agreed clarification'` for an answer within the existing contract. `resume JOB` restarts an interrupted worker. A change of business meaning calls for an updated contract, approval and a new job. Use `--workspace DIR` before the subcommand on every invocation for that workspace.

## Checks and evidence

Install the type checker with `.venv/bin/python -m pip install -r requirements-typecheck.txt`. Run `./scripts/check-types` to check every authored Python file, including tests, demos, DAGs and scripts. The same check runs on the staged snapshot and in GitHub Actions. Install the [development dependencies](docs/verification.md#set-up-the-development-checks) for the full test suite. Run `./scripts/check-coverage` to measure Python statements and branches, including child processes.

Run `./scripts/format-code` to check authored code in your checkout, including new files. Run `./scripts/format-code --write` to apply mechanical formatting. Write the explanation yourself when a documentation check fails. The Git hook checks the index, so stage the corrected source before committing. See the [verification guide](docs/verification.md) for setup and scope.

For agent and human contributors, activate the repository hook after installing the host dependencies:

```sh
./scripts/install-git-hooks
./scripts/check-staged
```

Edit-time checks use the working tree. Git checks the staged snapshot, the independent verifier checks the proposed build, and delivery checks the actual rows. See the [four feedback gates](docs/verification.md#four-moments-for-feedback).

```sh
./pipe --workspace "$work" check equipment
./pipe --workspace "$work" verify equipment --seed 42
.venv/bin/python -m unittest discover -s tests -v
```

`check` runs static checks, including Ruff for Python and SQLFluff for SQL. `verify` exercises the contract with disposable data. It compares outputs with the approved examples, repeats and reorders deliveries, and interrupts a publication before retrying. A passing job receipt identifies the exact candidate that `apply` can install. To investigate an unexpected output, use the job ID for a build, the journal path for a standalone verifier run, or the target database and delivery ID for ingestion. The [diagnostics skill](.agents/skills/pipeline-diagnostics/SKILL.md) lists the commands and explains how to confirm whether a delivery committed. The [repository map](AGENTS.md) directs agents to the relevant workflow.

## Choose a coding runner

Codex is the default adapter. Both `build` and `run` also accept a local executable that implements the [worker protocol](docs/worker.md). For example, pass `--worker-command '["/opt/pipeline/bin/team-worker","--profile","local"]'` when launching a job. The controller records the selection and uses it on resume. Every provider submits SQL proposals to the same local verifier.

## Documentation by task

| I want to… | Guide |
|---|---|
| Define grain, keys, units and worked output examples | [Contract authoring](docs/contracts.md) |
| Prepare a CSV file, SQLite snapshot or simulated Pub/Sub delivery | [Local source formats and replay behavior](docs/sources.md) |
| Install from a clean checkout, follow a job, diagnose data or recover an interrupted application | [Operations runbook](docs/operations.md) |
| Understand the acceptance cases, seed, evidence and receipt limits | [Verification guide](docs/verification.md) |
| Trace a delivery or extend a source, warehouse or worker | [Architecture and extension walkthrough](docs/architecture.md) |
| Connect another model or local executable | [Worker protocol](docs/worker.md) |

## Browse the source

Start the read-only Watermark Console from the checkout with the workspace and DuckDB file used for ingestion.

```sh
.venv/bin/python -m watermark_console --workspace "$work" --database "$db"
```

Open the printed localhost address. The left pane browses the current factory source and the chosen workspace's contracts and installed SQL. Markdown opens as a formatted document. Select a table in the upper-right DuckDB pane to page through its rows. The lower-right activity pane follows deliveries or coding jobs. Select a specific run to hold that selection while new events arrive. Data and activity refresh every four seconds while the tab is visible. The open file and expanded folders also refresh automatically. Editing the console HTML, JavaScript or CSS reloads the tab with the same selected file.

Drag the center vertical divider to resize both columns or the horizontal divider to resize both rows. The four quadrants stay aligned, and the browser remembers each proportion on reload. Focus either divider and use its arrow keys to move it, or double-click to restore an even split. Narrow screens stack the panels.

The upper-right quadrant stacks the source inspector above DuckDB. Choose a scheduled product to see its verified CSV or NDJSON input, or select a table in its live SQLite feed. The horizontal divider supports dragging and arrow keys. Each inspector keeps its own selection as data refreshes. To inspect an additional local file, pass `--source /path/to/input.csv` or `--source /path/to/store.sqlite` when starting the standalone console. Repeat the option for multiple sources. Previews show up to 40 rows and 48 columns.

For binary columns, DuckDB returns byte lengths to the viewer. The preview displays those lengths without copying payloads into Python. Delivery status in the viewer uses the same DuckDB commit-marker check as the CLI. The viewer opens brief read-only connections. A database in use by a writer can temporarily be unavailable. The delivery journal defaults to the SQLite companion file next to the database. Pass `--journal FILE` for a custom location, and use the same `PIPE_STATE_DIR` as the build to see its jobs and receipts. The viewer binds to loopback and its table browser reads up to 40 rows per page.
