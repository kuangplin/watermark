# What the retail rehearsal exposed

## Failures found and fixed

| Observation | Change | How to reproduce |
|---|---|---|
| Older semantic releases needed manual activation after every delivery. | Opt in with --follow. Unchanged runs do not produce new revisions. | Compare two polls with the Returns history. |
| Replaying identical data hid a bug. An additional seven units changed the physical release ID and blocked a safe refresh. | Compare retained verified manifests excluding only input_sha256. | changes.py verifies 270 becomes 277. |
| A model edit can change business meaning without changing the output schema. | Hold automatic activation on any model difference. Verify and redeploy explicitly. | Even a SQL comment change holds the release. |
| A failed trusted check can leave a previous report visible. | Check release and publication status on every read and withhold the stale answer. | A negative sale triggers negative_quantity. Both the run and query fail. |
| A missing PII classification was treated like an explicit non-PII classification. | Require a reviewed non-PII source. | Inspect semantic.check and synthetic column metadata. |
| Separate product graphs could not identify consumers of the same business dimension. | Explicit global dimension aliases, project graph revisions and OWL inference. | impact store --concept returns three products. |
| A draft could change units without drawing attention. | Preview flags changed fields. Deploy requires --accept-breaking. Rollback revalidates the previous definition. | Run the shared_catalog regression in tests/test_project.py. |

## What changed in the migration workshop

[Meridian](../meridian/README.md) addresses the first three findings below in a separate, synthetic project. It adds dated credits and snapshots, governed cross-product models, a DuckDB reader, a generated scaffold, independent controls and a local doctor. The original three-product tutorial still demonstrates its simpler conventions. The remaining production questions apply to both labs.

## Original three-product priorities

1. **Add real time semantics before calculating trends.** One observation period cannot answer which return rates increased. Publish event dates, return-to-sale keys, reporting windows and stable store/product IDs. Use latest-per-snapshot inventory with correction handling. Test a late return and a restated sale.
2. **Define approved joins and ratios.** Explicitly declare cardinality, denominator, zero behavior, cohort and compatible snapshot policies. Aggregate each side independently before joining. Include a many-to-many fixture that must fail. Today's shared concepts are discovery links only.
3. **Remove manual template replacement.** Add a schema-driven scaffold, independent expected-answer authoring, an immutable DuckDB input adapter and a project doctor that checks the CLI, runtime, JDBC driver, permissions and release compatibility. The current MCP tool provisions only this known retail scenario.
4. **Scale publication management.** The local JSON registry rewrites history per activation. Add a transactional catalog, retained graph exports, migration for legacy active.json, namespaced concept ownership and dependency-scoped refresh batches. A failed dependency currently holds an entire global refresh batch. Manual per-source refresh remains isolated.
5. **Exercise a production scheduler before enabling unattended operation.** The foreground watcher and CLI were tested locally. Airflow, distributed locks, crash recovery, concurrent writers, approval identity and source-lag SLAs remain unverified. max-age measures time since report commit. Source timestamps require their own watermark.
6. **Keep operational safeguards separate from the learning interface.** The local browser executes bounded operations against a trusted synthetic project. Production needs authentication, per-product authorization, query budgets, durable audit and secret management. No unrestricted SQL or SPARQL editor was added.
