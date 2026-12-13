# Meridian operator and learner guide

[Start here](../README.md#start-with-meridian) · [Field guide](../docs/meridian-course.md) · [Design and diagrams](../docs/meridian-architecture.md) · [Migration playbook](../docs/migration.md) · [Tests](../docs/testing.md)

Meridian is a small fictional department store with a real reporting problem. Four teams call different figures “net sales”. Open the lab before reading the answer key. The fastest useful result is to find the extra $140 in Marketing’s report.

## Start a lesson

On the prepared Mac, open [Open Meridian.command](../Open%20Meridian.command) and leave its terminal running. Or run the following from the Graph Lab root. Python 3.9.6 and Node 24 were used here. The portable ZIP includes `dist`. A source checkout also needs `npm ci` and `npx vite build`.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m meridian doctor
.venv/bin/python server.py
```

Open [Meridian](http://127.0.0.1:8765/#meridian). Stop the server with Control-C. It listens on loopback and serves the built web assets. If a second checkout is already running, use `.venv/bin/python server.py --port 8766` and open the URL printed in the terminal. Rebuild after editing TypeScript and restart the Python process after editing server code. Keep all the inputs synthetic. The app has no sign-in.

The doctor checks current evidence, compares the graph results and lists optional build tools. A missing tool does not prevent a healthy sample lesson. The tool check inspects files and CLI support. Only a live build tests Java, JDBC and a fresh reformulation together.

| What you see | What executes | What comes from a previous run |
|---|---|---|
| Sample replay | DuckDB creates the legacy warehouse and separate journal. The checked SQL runs over temporary views, RDFLib builds triples, the planner and all exercises run. | The compiled catalog, profile, stage evidence, graph files and Ontop bindings came from a real synthetic build. |
| Watermark releases | The same server reads the local release registry, verifier receipts, stage markers and physical refined tables. | The graph tab starts from the latest checked trace for those releases. **Run Ontop** starts Java and records a fresh query ID only after parity checks. |

**Reset exercise** clears lesson selections for this browser and appends a reset to its local decision history. The data and audit entries remain. A separate browser profile has a separate learner ID. The role selector simulates responsibilities. It cannot authenticate an approver.

## Inspect the answers without a browser

Use a second shell from the Graph Lab root. These commands work with either mode. Filters are equality comparisons. The program treats the final closed fiscal week as Nov 30 through Dec 6, 2026.

```sh
py="$PWD/.venv/bin/python"
"$py" -m meridian legacy --period W2
"$py" -m meridian trace L5
"$py" -m meridian product refunds
"$py" -m meridian metric net_sales --group week_id --filter channel=Online
"$py" -m meridian lineage net_sales
"$py" -m meridian impact refunds
"$py" -m meridian graph
"$py" -m meridian ask 'Why did online net sales decline last week?'
"$py" -m meridian ask 'Revenue recently'
"$py" -m meridian compare
"$py" -m meridian checks
"$py" -m meridian benchmark
```

Expect $210 then $100 online, fifteen upstream products for net sales, ten SPARQL rows and nine passing controls. The decline decomposes into −$160 of gross sales, +$10 from lower discounts and +$40 from lower refunds. These contributions add to −$110. The fixture cannot tell us *why* people bought less. “Revenue recently” should ask for clarification.

To force a fresh sample without touching your usual work, run `"$py" -m meridian --root "$(mktemp -d)" doctor`. The global `--root` flag precedes the command. The web server uses the default project `.meridian/`.

## Build the complete live project

**On the prepared Mac** the Watermark checkout and JVM are already installed. The default project was built with the commands below. Pick a separate directory for experiments. This command creates synthetic sources, uses the public framework commands and performs a real Ontop query. Allow a few minutes for the first run.

```sh
py="$PWD/.venv/bin/python"
project="$(mktemp -d)"
"$py" -m meridian --root "$project" build
"$py" -m meridian --root "$project" history
"$py" -m meridian --root "$project" graph --refresh
"$py" -m meridian --root "$project" checks
```

Omit `--root "$project"` to build the default project. An unchanged repeat verifies the existing 28 deliveries. A fresh graph query ID is expected. The build can resume from a generated scaffold with no prior delivery. An unreadable publication, open incident, mismatched receipt, source change or unknown database holds the build. Investigate with `watermark status NAME` before considering any new delivery. A partially published local warehouse cannot silently become a sample.

When reviewing the prepared Mac, distinguish historical attempts from active releases. An earlier read conflict led to two extra test deliveries for carts and regions. The prepared project retains that history. There are 28 active releases. We verified a clean build published 28 deliveries and an unchanged repeat published zero, even with a second reader connected.

**Live setup in this repository.** From `graph-lab/`, use the parent Watermark checkout. Keep its host environment separate from the lab environment. After installing the framework host tools, run the following to configure the older signed Department example as well.

```sh
export WATERMARK_HOME="$(cd .. && pwd)"
printf '%s\n' "$WATERMARK_HOME" > Retail/checkout.txt
export PATH="$WATERMARK_HOME:$PATH"
watermark semantic --help
```

Meridian resolves the framework from `WATERMARK_HOME`, then `Retail/checkout.txt`, then the parent checkout. The live graph runner uses the Mac layout below. Keep the complete Ontop distribution, including its library folder, together. No JVM or database driver binaries ship in the sample.

| Runtime location under `Watermark-Lab/runtime/` | Tested component |
|---|---|
| `ontop` and `lib/` | Ontop CLI 5.5.0 |
| `jdbc/duckdb.jar` | DuckDB JDBC 1.3.2.0 |
| `jdk*/Contents/Home/bin/java` | Java 21 |

## Watch one product appear

This is the manual version of the first few calls in [build.py](build.py). Use a new scratch directory with the live tools above. The example never labels real records synthetic.

```sh
py="$PWD/.venv/bin/python"
project="$(mktemp -d)"
"$py" -m meridian --root "$project" seed
(
  cd "$project"
  watermark init
  watermark semantic profile --database legacy.duckdb
  watermark semantic adopt refunds --database legacy.duckdb --table refunds --key refund_id --owner finance --synthetic
  cat pipelines/refunds/pipeline.yaml
  watermark build refunds
  watermark verify refunds
  watermark run refunds
  watermark verify refunds --env local
)
"$py" -m meridian --root "$project" build
(
  cd "$project"
  watermark status refunds
  watermark semantic measure meridian --metric net_sales --group-by week_id --filter channel=Online
)
```

Compare raw, trusted and refined transforms in [Pipelines](http://127.0.0.1:8765/#meridian/pipelines) for the default project. The adapter reads a bounded, ordered snapshot in a read-only transaction. It feeds the existing CSV release format in memory. The identity pipelines preserve the small source records. The business joins live in the [nine analytical models](model/). This adapter supports nonempty synthetic base tables with one populated string key, strings, integers and no nulls. It is a snapshot exercise. A production change feed needs correction, deletion and replay policies.

## Where the evidence lives

| Look here | What you can establish |
|---|---|
| [Original tables](../Retail/department/seed.sql), [extensions and reports](legacy.sql), [Finance journal](finance.sql) | How to reconstruct 121 source records in 28 tables and nine separately authored journal entries |
| [Product identities](model/products.yaml), [contracts](model/bundle.yaml), [expected answers](golden.yaml) | The business inputs that must be reviewed before making a change |
| `.meridian/commands.jsonl`, `pipelines/` and `receipts.json` | Which public commands executed, the generated authoring files and live verification results |
| `.meridian/.watermark/local/` | Framework-owned registry, releases and DuckDB. Use the CLI for changes. |
| `.meridian/current.json` and `.watermark/bundles/meridian/<revision>/` under the project | The selected revision, source and artifact digests, SQL, RDF, shapes and mapping |
| `.meridian/ontop-<revision>.json` | Last successful query ID, native SQL, bindings and duration for that revision |
| `.meridian/progress.sqlite` | Per-learner decision history. Download review includes the latest 30 entries plus current controls, routes and policy totals. |
| [Portable evidence](sample/) | Synthetic captured material for a machine without Watermark |

`compile` recopies the reviewed model files, compiles against existing publications, compares source rows, evaluates controls and refreshes Ontop before replacing the selector. A failed candidate leaves the selector alone. A changed active release can still make that selector unreadable. Stop, reconcile and recompile. Never edit generated hashes to clear a failure. `freeze` is for maintainers only. It replaces the tracked synthetic sample from a live project. Review its diff and rerun both suites before sharing.

## Agent and tool interface

[Request](tools.py) is shared by the CLI and the loopback POST endpoint `/api/meridian`. Both accept named, typed operations. The browser checks responses using [Zod](web/api.ts). SQL comes from reviewed models. Tool users can select names, dimensions and values.

```sh
printf '%s\n' '{"action":"metric","name":"net_sales","group":"week_id","filters":{"channel":"Online"}}' |
  .venv/bin/python -m meridian tool
```

For MCP, use the absolute path to [mcp.sh](mcp.sh) as a stdio server command. It exposes `discover_metrics`, `get_lineage`, `get_impact`, `query_metric`, `ask_retail`, `verify_totals` and `compare_graphs`. The bridge runs validated requests in the lab interpreter. It cannot promote releases or send arbitrary SQL. The prepared Mac has a separate client environment. To create one from scratch, use Python 3.12.

```sh
python3.12 -m venv Watermark-Lab/.agent
Watermark-Lab/.agent/bin/python -m pip install -r Watermark-Lab/agent-requirements.txt mypy==1.19.1
Watermark-Lab/.agent/bin/python meridian/test_mcp.py
```

## Changing a lesson

Edit [lessons.yaml](lessons.yaml), regenerate with `.venv/bin/python -m meridian.course --write` and run `bash Retail/department/check.sh fast`. The hook checks the workbook against the lesson source. Read [testing](../docs/testing.md) before running the longer live and browser gates.
