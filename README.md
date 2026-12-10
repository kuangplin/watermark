# Watermark

Build a local DuckDB pipeline from a source contract and worked examples. A new workspace starts empty. Humans and conversation agents use the same `./pipe` commands. The inputs supported here are CSV files, read-only full snapshots of one SQLite table, and simulated Pub/Sub deliveries in local NDJSON files.

## Start the scheduled lab from a fresh clone

From the checkout root on an Apple Silicon Mac:

```sh
./scripts/install-runtime
./lab up
./lab verify
```

With a local Docker Engine already running on Linux, skip the Mac installer. Startup opens a four-pane browser workspace with repository source, DuckDB, Airflow and activity logs. The local Airflow UI opens with admin access and no sign-in. Verification follows a real scheduled task through its DuckDB commit. Use `./lab sleep` to release the dedicated VM's memory. For supported hosts, exact versions, ports and recovery, see the [setup guide](docs/setup.md) and [version manifest](environment/versions.env). Agents can use the [lab setup skill](.agents/skills/lab-setup/SKILL.md).

## Repository layout

The checkout contains the **factory**. The **workspace** selected with `./pipe --workspace DIR` contains the products you build. The explorer shows files from both, so an installed model can appear alongside the factory source even when it lives outside the checkout.

| In the checkout | What it owns |
|---|---|
| [pipe](pipe), [cli.py](cli.py) | Operator and agent commands for creating, verifying, installing, and running a pipeline. |
| [controller/](controller/) | The coding job lifecycle, worker requests, candidate snapshots, verifier receipts, and installation. |
| [factory_core/](factory_core/) | Delivery stages and the interfaces for reading a source, updating the warehouse, and recording events. |
| [adapters/](adapters/) | Concrete source readers, DuckDB operations, and coding-worker integrations. |
| [harness/](harness/) | Contract validation, runtime wiring, telemetry, lint checks, and executable acceptance cases. |
| [environment/](environment/), [lab](lab), [scripts/](scripts/) | Container setup, the example Airflow DAG, scheduled-delivery verification, and the Mac runtime installer. |
| [viewer.py](viewer.py), [repo-explorer.html](repo-explorer.html), [assets/](assets/) | The local HTTP service and the four-pane Watermark interface. |
| [examples/golden/](examples/golden/), [tests/](tests/) | Worked contracts and sample inputs, plus regression tests for the factory. |
| [AGENTS.md](AGENTS.md), [.agents/skills/](.agents/skills/), [docs/](docs/) | Agent routing, task procedures, and engineering guides. |

**Inside a product workspace**, the approved definition lives at `contracts/NAME/contract.json`. The installed SQL is grouped by layer in `pipelines/trusted/NAME.sql`, `pipelines/refined/NAME.sql`, and `pipelines/publish/NAME.sql`. The factory captures raw data during delivery. To trace a build or a delivery across these boundaries, see the [architecture walkthrough](docs/architecture.md).

## Build and use the equipment example

From the repository root, install the Python dependencies and make a fresh workspace. The default coding worker uses a signed-in `codex` CLI on `PATH` and sends the approved contract, examples, candidate SQL and failure details to its model service. You can select another [coding worker](docs/worker.md) at launch. Ingestion and independent verification run locally.

Use a Python interpreter compatible with the pinned DuckDB package. The tested Mac setup uses Python 3.9.6 for the factory. If the terminal defaults to Python 3.15, use `/usr/bin/python3 -m venv .venv` on this Mac for the first line below. DuckDB 1.3.2 has no prebuilt Python 3.15 wheel for Apple Silicon.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
work=$(mktemp -d)
./pipe --workspace "$work" list
./pipe --workspace "$work" build equipment --contract examples/golden/equipment/contract.json
```

The build waits for the job and applies its SQL on acceptance. Keep the job ID from its output. The example publishes a count and peak temperature in °C per site. Ingest the equipment file twice to see how the approved key handles replay.

```sh
db="$work/equipment.duckdb"
./pipe --workspace "$work" ingest equipment examples/golden/equipment/input.csv "$db"
./pipe --workspace "$work" ingest equipment examples/golden/equipment/input.csv "$db"
.venv/bin/python - "$db" <<'PY'
import sys
import duckdb

with duckdb.connect(sys.argv[1], read_only=True) as db:
    print(db.sql('SELECT * FROM published_equipment ORDER BY site').fetchall())
PY
./pipe --workspace "$work" runs equipment --database "$db"
```

After both deliveries, north still has two readings and a peak of 12. South has one reading and a peak of −1. Each `ingest` returns its own delivery ID. Use `logs equipment --database "$db" --run DELIVERY_ID` with the same `./pipe --workspace "$work"` prefix to see that delivery's stage events.

## Build your own pipeline

Choose the source adapter and table if applicable, define the input and output keys, then give the expected rows for representative deliveries. Start with the [contract format](docs/contracts.md). The [intake skill](.agents/skills/pipeline-intake/SKILL.md) guides a conversation agent through ambiguous business decisions. `examples/golden/` contains optional worked contracts and data.

Use `build NAME --contract FILE` for the complete flow. To run in the background and control when the verified SQL is applied, use the commands below. Replace `NAME`, `FILE`, and `JOB` with your contract ID, contract path, and the ID returned by `run`.

```sh
./pipe --workspace "$work" create NAME --contract FILE
./pipe --workspace "$work" run NAME --budget 2
./pipe --workspace "$work" status JOB
./pipe --workspace "$work" apply JOB
```

The budget counts model turns. Apply after `status` reports `accepted`. A `needs_input` job shows the question to take to the owner. Use `resume JOB --answer 'agreed clarification'` for an answer within the existing contract. `resume JOB` restarts an interrupted worker. A change of business meaning calls for an updated contract, approval and a new job. Use `--workspace DIR` before the subcommand on every invocation for that workspace.

## Checks and evidence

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
| Trace a transaction or implement a new reader, warehouse or trace sink | [Architecture and extension walkthrough](docs/architecture.md) |
| Connect another model or local executable | [Worker protocol](docs/worker.md) |

## Browse the source

Start the read-only lab viewer from the checkout with the workspace and DuckDB file used for ingestion.

```sh
.venv/bin/python viewer.py --workspace "$work" --database "$db"
```

Open the printed localhost address. The left pane browses the current factory source and the chosen workspace's contracts and installed SQL. Markdown opens as a formatted document. Select a table in the upper-right DuckDB pane to page through its rows. The lower-right activity pane follows deliveries or coding jobs. Select a specific run to hold that selection while new events arrive. Data and activity refresh every four seconds while the tab is visible. Use Refresh to reload the source tree and selected file too.

The viewer opens brief read-only connections. A database in use by a writer can temporarily be unavailable. The delivery journal defaults to the SQLite companion file next to the database. Pass `--journal FILE` for a custom location, and use the same `PIPE_STATE_DIR` as the build to see its jobs and receipts. The viewer binds to loopback and its table browser reads up to 40 rows per page.
