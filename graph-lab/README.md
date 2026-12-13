# Graph Lab and Watermark

From the Watermark root, run `./watermark setup lab` to install and verify all four workspaces and launch the local UI. [Complete setup](../docs/setup.md#complete-local-setup) also starts the scheduler. The platform downloads are pinned in [runtime.env](runtime.env). [The examples installer](setup-examples.sh) verifies existing deliveries before reusing them.

Start with a receipt. A customer bought two beauty items for **$160**, received a **$20** discount and later received **$10** and **$15** refunds. The sale contributed **$115** to net sales. A database join can easily count the $160 twice. This lab lets you inspect the rows, business definition, graph, generated queries and independent check that catch that mistake.

All four workspaces use invented data. The department stores are Macy’s-style examples. Their figures and rules are fictional.

## Start with Meridian

Open [Meridian Department Stores](http://127.0.0.1:8765/#meridian) or double-click [Open Meridian.command](Open%20Meridian.command) on the prepared Mac. On a new machine, [start the local server](#start-from-a-terminal). A replay with real DuckDB queries works without an external Watermark checkout or Java.

**From a Watermark clone** run `cd graph-lab` and follow [the terminal setup](#start-from-a-terminal). The source includes the synthetic sample and captured query evidence. Live builds use the framework one directory up.

**The exercise** is to take over three incompatible weekly dashboards, explain every difference to Finance and move one consumer at a time. Begin with the numbers. Introduce each layer when it solves a problem you can reproduce.

| Time | Try this | How to check your reasoning |
|---|---|---|
| 5 minutes | In [Legacy reports](http://127.0.0.1:8765/#meridian/legacy), switch weeks and trace L5. Inspect the Marketing SQL and its rows. | Marketing reports $805 against a $665 journal. Explain the $140 difference and why the first week still matches. |
| 15 minutes | Follow refunds through Warehouse, Pipelines and Data products. Select Net sales by fiscal week in [Metrics](http://127.0.0.1:8765/#meridian/metrics). | Find the owner, key, publication marker and generated SQL. Reconcile $360 and $305. Then test the posting-date policy. |
| 15 minutes | In [Knowledge graph](http://127.0.0.1:8765/#meridian/knowledge) follow the upstream dependencies. In Virtual graph trace a variable into R2RML and SQL. Ask the [agent](http://127.0.0.1:8765/#meridian/agent) about promotional events. | Explain how ten bindings describe six lines. Show why two offers earn $65 and $35 of a single $100 member sale. |
| 20 minutes | Try [Compare paths](http://127.0.0.1:8765/#meridian/compare) and the [Failure lab](http://127.0.0.1:8765/#meridian/failures). Rehearse a partial cutover, a definition change and rollback in the [Migration desk](http://127.0.0.1:8765/#meridian/desk). | Keep one dashboard on its old route and try retiring the views. Download your review and explain the hold to its owner. |

Use the [22-lesson field guide](docs/meridian-course.md) or open it [inside the app](http://127.0.0.1:8765/#meridian/guide). It includes predictions, exercises and answers. For a team workshop, take the [migration playbook](docs/migration.md) and [copy the decision worksheet](docs/migration-worksheet.md).

**Build and review** with the [Meridian runbook](meridian/README.md), [architecture, data dictionary and sequence diagrams](docs/meridian-architecture.md), [39 metric contracts](meridian/model/bundle.yaml), [28 physical products](meridian/model/products.yaml), [expected answers](meridian/golden.yaml) and [test matrix](docs/testing.md).

The prepared project uses real Watermark releases. The portable sample recreates the sources and replays captured publication evidence. Only **Run Ontop** issues a fresh virtual query in the browser. The agent uses a bounded vocabulary. Role choices and dashboard routing are local simulations.

## Choose a workspace

| Open on this Mac | What you learn | Where to start reading |
|---|---|---|
| [Meridian](http://127.0.0.1:8765/#meridian) | Migrate an existing warehouse, compare graph strategies, diagnose failures and rehearse a cutover | [Start with Meridian](#start-with-meridian) |
| [Department store](http://127.0.0.1:8765/#department) | Nine published products, seven dimensions, nine metrics, live Ontop and verification | [Follow line L5](#follow-line-l5) |
| [Watermark](http://127.0.0.1:8765/#watermark) | Three separate sales, returns and inventory products. Explore shared identifiers, versions and the CLI | [Watermark tutorial](Retail/README.md) |
| [Playground](http://127.0.0.1:8765/) | Ask a question using a limited grammar. Inspect RDFLib inference, SQL and an evidence report | [Playground exercises](docs/playground.md) |

For a smaller starting point, the [single-product tutorial](Watermark-Lab/README.md) traces a returns publication and its four MCP tools.

The browser links require a running local server. On the prepared Mac, double-click **Open Department Store.command**. If the server is already running, refresh the page. Restart it after backend changes. A browser refresh reads the previous result. **Run & verify** executes a new review.

The workspaces have independent fixtures. The playground uses Sunday–Saturday fiscal weeks and an in-memory database. The department store uses Monday–Sunday weeks and persisted Watermark releases. The three-product example has one inventory snapshot. Comparing their totals or adding stock snapshots together would give misleading results.

## Follow line L5

The following shorter walkthrough uses the original **Department store** workspace. It assigns a single campaign per sale. Meridian extends the same receipts with weighted offers and historical dimensions.

1. Open **Virtual rows**. Find L5 on transaction T4. Customer C3 bought product P2 at Union Square on December 4. Campaign F3 connects the Gift offer to Friends and Family. Find the original IDs in [seed.sql](Retail/department/seed.sql).
2. L5 appears twice because two refunds refer to it. **SPARQL** requests each optional refund. **Ontop SQL** shows the SQL Ontop produced to resolve those relationships in DuckDB. The seven returned rows describe six distinct sale lines.
3. Open **Contracts**. Net sales subtracts discounts and returns from gross sales. **Ontology** connects that formula to its inputs and owner. **R2RML** describes how table identifiers become graph resources and how columns supply properties.
4. In **Metric SQL**, find the credits calculation. It groups refunds by line before joining them to purchases. L5 contributes $160 − $20 − ($10 + $15) = $115. Summing the expanded rows directly would count both gross and discount twice.
5. Select **Metrics → Net sales → Week**. Expect $360 and $305. A $40 refund on L1 posted in the second week reduces the first week, when the sale happened. The $55 decrease describes what changed. The fixture provides no evidence that a promotion caused it.
6. Choose **Promotion**, then **Event**. A card offer spans two events. An event can have several offers. The purchase references one campaign, so the join is unambiguous. See [all nine relationships and business rules](docs/layers.md).
7. Inspect **Releases** and the query ID. Run again. A new query ID with the same releases and amounts is expected. The results come from the latest local trace (Retail/department/trace.json). Selectors switch between verified groups without rerunning SQL.

## How the pieces fit

```mermaid
flowchart TD
    A[Seed DuckDB] --> B[CSV deliveries]
    B --> C[Watermark raw → trusted → refined]
    C --> D[(Published DuckDB)]
    E[Reviewed model.yaml] --> F[Metric compiler]
    E --> G[Ontology and R2RML]
    D -->|schema and release IDs| G
    G --> H[Ontop]
    I[Fixed SPARQL] --> H
    H -->|native SQL| D
    F -->|aggregate SQL| D
    D -->|sale and refund bindings via Ontop| J[Python verification]
    D -->|metric rows| J
    J -->|all checks pass| K[Published trace]
    K --> L[Department screen]
```

The graph describes how things connect. The semantic contract defines how to count them. DuckDB stores the facts. Ontop translates graph patterns into SQL on demand. The independent Python check reconstructs each metric from the resulting rows. It can catch an incorrect aggregation even when SQL runs successfully. Both paths share the fixture and parts of the model, so hand-calculated examples still matter.

| If you want to understand… | Read in this order |
|---|---|
| Business vocabulary, keys, grain, calculations and graph standards | [Layers and data dictionary](docs/layers.md) → [YAML](Retail/department/model.yaml) → [compiler](Retail/department/graph.py) |
| What happens on bootstrap, a click, a failure or a retry | [Sequence diagrams](docs/sequences.md) → [bootstrap](Retail/department/publish.py) → [run](Retail/department/run.py) |
| How to run, review changes, schedule a job or recover | [Operator guide](Retail/department/README.md) → [approval checks](Retail/department/gate.py) |
| How to test a change and what remains unverified | [Coverage and scenarios](docs/testing.md) → [test runner](Retail/department/check.sh) |
| Data types crossing the application | [Python contracts](Retail/department/contracts.py) → [HTTP routes](server.py) → [TypeScript screen](Department.tsx) |

## Start from a terminal

Run from this directory. Python 3.9.6 was used on this Mac. The prepared Mac has a built frontend in dist. On a fresh checkout, use Node 24 and Python 3.9 for the steps below. Keep this environment separate from the framework environment at the repository root.

```sh
npm ci --ignore-scripts
npx vite build
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python evaluate.py
.venv/bin/python server.py
```

Use Control-C to stop the server. For frontend changes use Node 24, run `npm ci`, then `npx tsc` and `npx vite build`. A fresh Python install supports the playground and Meridian replay. Live department queries also require the matching Watermark checkout, published project, Java, Ontop and DuckDB JDBC driver described in the [operator guide](Retail/department/README.md).

## Verify a change

From the Watermark root run `./scripts/install-git-hooks`. The shared hook runs the lab's offline suite on an isolated staged snapshot when lab files change. Install the lab dependencies above before committing a lab change.

Run `bash Retail/department/check.sh fast` for quick working-tree feedback. Use `bash Retail/department/check.sh` for both live suites, fresh warehouse builds, recovery tests, coverage, benchmarks, types, MCP and frontend build. With the server running, add `browser` to run both Chrome regressions. The [test matrix](docs/testing.md) records prerequisites, coverage and open scenarios.

**Keep this local and synthetic.** The server listens on loopback and exposes sample rows and code. Anyone with access to this server can inspect the examples. There is no user authentication. The department workflow runs a fixed query and deterministic tools. The playground uses grammar rules. Neither requires an LLM or hosted service.
