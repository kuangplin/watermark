# Department store operator guide

[Start with the receipt](../../README.md) · [Layers](../../docs/layers.md) · [Sequences](../../docs/sequences.md) · [Test matrix](../../docs/testing.md)

## Prerequisites

Use the prepared Mac for the full flow. Confirm that Retail/checkout.txt points to the matching checkout containing the watermark executable. Java, Ontop and DuckDB JDBC live under Watermark-Lab/runtime. The runtime is machine-specific. The checked delivery CSVs, verified local database and signed release hashes belong together. Moving the source folder alone will not recreate that environment.

Install the root requirements into the lab virtual environment. The development requirements also install coverage and mypy. Keep the scheduler in its own environment.

## Run locally

From the Graph Lab root with the existing Watermark checkout in Retail/checkout.txt, the lab Python environment, OpenSSL and the bundled Mac Ontop runtime available, run these commands.

```sh
cd Retail/department
../../.venv/bin/python publish.py
../../.venv/bin/python run.py
../../.venv/bin/python test_department.py
```

* [seed.sql](seed.sql) creates the source. [publish.py](publish.py) bootstraps once and skips products with a published marker. It reads DuckDB schema and writes Watermark YAML, examples, checks and SQL. Watermark still receives CSV deliveries. Each product has its own raw, trusted and refined layers. The local command log (project/commands.jsonl) includes initial failed scaffolding attempts. A marker is a bootstrap shortcut. Subsequent verification reads actual publication state.
* [model.yaml](model.yaml) is the lab extension's multi-metric contract. [graph.py](graph.py) compiles it. The first column is each table's primary key. Matching names on other tables declare links for this reviewed schema. Key and referential checks run before execution. [Shapes](shapes.ttl) constrain metadata. RDFLib checks that all metrics reach a physical column. This extension uses public Watermark commands and its local warehouse. The original semantic registry and MCP tools still expose the earlier products.
* [run.py](run.py) checks signed files, releases, row equality, dates, joins, graph metadata and the results of both paths. The local trace.json is the visible result. The history directory contains candidate evidence, including attempts interrupted before rename. Only trace.json identifies the published result. Avoid running the crash test during another review.
* [gate.py](gate.py) verifies a **synthetic reviewer** signature over hashes in approved.json. The disposable signing key was discarded. To change a fixture in a separate copy, review the candidate releases and update versions.json, export gate.manifest() as JSON to approved.json, sign it with an external reviewer key using openssl dgst -sha256 -sign KEY -out approval.sig approved.json and provision the matching public key as reviewer.pem. The local public key and verifier are writable by the workspace owner. This demonstrates tamper detection within a trusted lab. It does not authenticate a human.

## When something fails

| Symptom | Inspect | Recovery |
|---|---|---|
| No valid trace | trace.json or the response alert | Rerun verification after fixing the cause. Never promote a history file just because it is newest. |
| Reapproval required | Digest difference against approved.json | Review changed inputs, compiler, query and release IDs. Restore the reviewed files or create a separately reviewed fixture. |
| Stale source | cutoffs.json and as_of | Confirm delivery completeness before advancing a cutoff. |
| Ineligible release or delivery mismatch | Watermark status, publication record and CSV | Resolve the failing physical publication before retrying the review. |
| Missing native plan | Ontop log configuration, Java and JDBC | Ensure query logging includes reformulatedQuery. The metric query cannot replace that evidence. |
| Lock held | Active CLI, browser job or scheduler | Wait for the active writer. A lock file can exist without a lock holder. |
| Metric mismatch | Compare both SQL tabs and individual bindings | Start with the first failing group. Check line identity, optional refunds, grouping and dates. |

## Scheduler and recovery

The local scheduler.log records the local Airflow run. Reproduce with an isolated Python 3.9 environment from this directory.

```sh
python3 -m venv /tmp/department-air
/tmp/department-air/bin/pip install -U pip
/tmp/department-air/bin/pip install apache-airflow==2.10.5 google-re2==1.1.20240702 'marshmallow<4'
PATH=/tmp/department-air/bin:$PATH bash rehearse.sh
```

The script creates a fresh Airflow home and starts a bounded scheduler with SQLite, SequentialExecutor and one scheduled run. Check the final state for success. The scheduler runs verification and trace publication against existing physical products. It leaves no recurring job. The standard Mac task runner stalled after fork. The version-specific mac_runner.py uses Airflow's exec path. The first launch also required putting the Airflow executable on PATH.

The tests exercise contention, process exit immediately before rename, retry, stale source cutoffs, changed review inputs, incorrect results, duplicate keys, orphan links, late returns and zero denominators. The local file lock covers trace writers only. The retry replaces a pending file without exposing partial output.

### Remaining production work

Use a shared transactional publication record with leases and fencing across hosts. Test worker loss and concurrent ingestion against real distributed infrastructure. Bind the reviewer to managed identity and protect the key and audit store. Replace fixture cutoffs with observed producer completeness and alert on breach. Add per-product entitlements before serving real data. This is a bounded local rehearsal with fixed questions and explicit mappings. Additional data sources, fiscal calendars and stock snapshots need their own contracts and tests.
