# Publish a semantic data product

A physical Watermark release defines how to produce a checked report. A semantic release binds an approved interpretation to a particular visible report. In this local example the question is “How many units are currently returned at each store?”

**Try a prediction.** The published rows are Downtown kettle 2, Downtown toaster 1 and Uptown kettle 1. There are three report rows, four units and two stores. Counting rows would answer a different question. The semantic product chooses SUM over total_units and allows store and product as grouping keys.

## First run

Use the [host setup](operations.md#1-set-up-a-clean-checkout). Existing checkouts should refresh the virtual environment with `.venv/bin/python -m pip install -r requirements.txt`. Java is optional until the Ontop section. Start in the repository root.

```sh
export PATH="$PWD:$PATH"
cd "$(mktemp -d)"
watermark create store_returns
watermark build store_returns
watermark verify store_returns
watermark deploy store_returns
watermark run store_returns
watermark verify store_returns --env local

watermark semantic create returns_analytics --from store_returns
cat semantic/returns_analytics/product.yaml
watermark semantic build returns_analytics
watermark semantic verify returns_analytics
watermark semantic deploy returns_analytics
watermark semantic discover returns_analytics
watermark semantic explain returns_analytics
watermark semantic query returns_analytics --metric returned_units --group-by store
```

Expect two rows, Downtown 3 and Uptown 1. The SQL, parameters, physical release ID, warehouse run UUID, commit time and semantic binding digest accompany the answer. All semantic commands emit JSON. They exit unsuccessfully on a refusal.

## How the pieces connect

```mermaid
flowchart LR
  C[Physical contract] --> B[Semantic compiler]
  Y[product.yaml] --> B
  B --> G[RDF metadata]
  G --> S[SHACL checks]
  G --> D[SPARQL discovery]
  B --> M[R2RML mapping]
  M --> O[Ontop]
  B --> A[Active binding]
  A --> Q[Metric SQL]
  Q --> P[(Confirmed DuckDB report)]
  O --> P
```

1. The [project CLI](../watermark_project/__main__.py) takes the project lock. The [compiler](../watermark_project/semantic.py) checks the draft against the physical output contract. The template is specific to store returns. For another compatible product edit every business field and replace the example rows and answers.
2. Build and verify both run the five draft examples in disposable DuckDB, check metadata with pySHACL and parse the mapping. The independent practice fixture uses 12, 8, 15 and 5 units. Its expected total is 40. The actual local publication has 4 units. This distinction lets a contract test stay stable as warehouse rows change.
3. Inspect `.watermark/semantic/returns_analytics/build/`. The metadata.ttl file describes the metric, owner, source and dimensions. The shapes.ttl file requires a single owner and source plus at least one dimension. The mapping.ttl file tells Ontop how to represent each refined row using an IRI derived from its composite key. Keep these generated files private. Edit the YAML.
4. Deploy rechecks the draft and calls [confirm](../watermark_project/operations.py) on the exact physical candidate. Successful activation replaces the local registry in one rename, including accepted definitions, physical run IDs, compiled artifacts, graph and event history. The build digest covers the definition. The deployment digest also covers its physical binding. Editing the draft leaves the active copy alone.
5. Discovery recreates the small metadata graph from the active copy and runs a fixed SPARQL query. It returns a metric IRI, owner and dimension for each supported grouping. Explain returns the frozen definition. Neither needs a persisted triple store.
6. Query validates the metric and dimensions, binds the filter value as a parameter and checks the visible receipt inside its DuckDB read transaction. The refined table is used only after publication checks. There is no separate SQL view called published_store_returns.

## Contract and query rules

| Field | Meaning |
|---|---|
| version | Semantic schema version 1 |
| source | Physical pipeline name in this local project |
| owner, unit | Accountable business owner and measurement unit |
| metric, column | Business identifier and single BIGINT output measure |
| dimensions | All VARCHAR output key columns in key order |
| aggregation, time | Only sum and current_snapshot |
| examples.rows | Dimension values in order followed by measure |
| examples.cases | Optional group_by and filter, then expected rows or an exact reject code |

Only non-PII physical products are accepted. Multiple dimensions are comma-separated. One equality filter is supported. Empty ungrouped SUM returns null. A known zero is different from a missing observation.

```sh
watermark semantic query returns_analytics --metric returned_units --filter product=kettle
watermark semantic query returns_analytics --metric returned_units --group-by store,product
# Expected refusals
watermark semantic query returns_analytics --metric returned_units --group-by customer
watermark semantic query returns_analytics --metric returned_units --group-by snapshot_time
```

The first query returns 3. The last two reject unsupported_dimension and non_additive_snapshot. A change from 12 units to 15 units between deliveries represents a new corrected state. Summing them gives 27 and double counts carried-forward lines. Even the difference of 3 may reflect corrections. A historical returns metric needs a different physical contract.

## Virtual RDF with Ontop

The [adapter](../adapters/ontop.py) runs the optional [Ontop CLI](https://github.com/ontop/ontop/releases/tag/ontop-5.5.0). The tested combination used Java 21, Ontop 5.5.0 and [DuckDB JDBC 1.3.2.0](https://repo.maven.apache.org/maven2/org/duckdb/duckdb_jdbc/1.3.2.0/). Extract the CLI into a dedicated directory and put the JDBC jar in its jdbc folder. Set JAVA_HOME to the Java home and ONTOP_CLI to the absolute ontop executable, or put ontop on PATH.

```sh
watermark semantic ontop returns_analytics
```

Ontop translates a fixed SPARQL SELECT through the generated R2RML mapping into SQL. Read the CSV field as row IRI, store, product and total_units. Compare its three rows to the grouped metric results. Metadata discovery asks which dimensions exist. Virtual RDF asks which records exist. Metric SQL computes the answer. No transactional triples are persisted.

The demonstration returns at most 100 rows with a 60-second timeout. The adapter creates temporary mapping, JDBC and query files and rechecks the physical receipt after execution. Run it on an idle local warehouse. The JDBC process may contend with another DuckDB writer. Do not expose the mapping as a standalone service against the live warehouse. That would bypass Watermark's checks.

## Recovery exercise

Run these in the disposable project after the first walkthrough.

```sh
watermark run store_returns
watermark semantic query returns_analytics --metric returned_units
# Expect a snapshot change refusal, even if totals are unchanged.
watermark status store_returns --json
watermark verify store_returns --env local
watermark semantic deploy returns_analytics
watermark semantic query returns_analytics --metric returned_units
```

Compare the run IDs. If confirmation fails, check the active release, report release, coverage, open incidents and report errors before redeploying. Repair the upstream publication first. For a broken draft, restore the reviewed YAML and verify it again. The default binding is pinned. The next section shows how to opt in to automatic updates.

## Shared catalog and impact analysis

These commands extend the example above. For older projects with active.json, the prior binding remains readable. Deploy once with the new CLI to register it. The [registry](../watermark_project/registry.py) persists metadata at `.watermark/semantic/registry.json` and never copies the transaction tables. Keep that file private. The CLI reads it under the same project lock used for other project commands.

Different products can map a local dimension to a common vocabulary identifier. Add the following optional top-level property to the authored YAML only after confirming the identifiers have the same meaning and scope across products.

```yaml
concepts:
  store: store
  product: product
```

A dimension without a mapping has a product-local identifier. Physical sources and metrics also have distinct resource identifiers. The namespace is suitable for one local project. Federating separate projects requires an organization-controlled namespace and identity policy.

```sh
watermark semantic preview returns_analytics < semantic/returns_analytics/product.yaml
watermark semantic deploy returns_analytics --follow --accept-breaking
watermark semantic catalog
watermark semantic impact store_returns
watermark semantic impact store --concept
watermark semantic history returns_analytics
```

The preview runs the fixture suite on the supplied YAML without activating it. Compare breaking fields before using --accept-breaking. The CLI guards changes to measure ID, unit, source, column, time, aggregation, dimensions and concept mapping. Owner and fixture changes are reviewed through version control. The flag acknowledges the detected differences. It cannot override an invalid definition or a failed publication.

The catalog holds the graph and a live confirmation status per product. The compiler connects the metric to its semantic product, published product, refined, trusted and raw layer. OWL RL computes the inverse impacts relation and transitive dependencies. A SPARQL query extracts pairs of metrics grouped by the same concept. A shared store identifier gives discovery, not permission to join. Verify reporting windows, keys and cardinality separately. An impact query with a physical name lists its downstream dependencies. With --concept it identifies products using a particular global dimension. A held product can still be inspected in the graph. Query and Ontop check the physical report again.

## Automatic publication and recovery

```sh
watermark semantic deploy returns_analytics --follow --max-age 86400
watermark run store_returns
watermark semantic refresh
watermark semantic watch --seconds 5 --cycles 2
```

The follow option applies to the local environment. It freezes the reviewed definition. Edits to product.yaml stay private until another deployment. Each manual run refreshes opted-in products for that source after the physical commit. For externally scheduled deliveries run the foreground watcher in the same project. Omitting --cycles polls until interrupted. The watcher releases its lock between polls. It never runs physical pipelines. One refresh checks all tracked products as a batch. A failed dependency holds that batch. Run refresh after recovery. Unchanged bindings produce no new revision. A finite watch exits on error. The continuous watcher emits a held reason and retries.

For fixed CSV releases, a new input changes the physical release ID. Watermark compares the retained, verified manifests. If only input_sha256 changed it can bind the new report automatically. A changed model, including SQL comments, requires explicit semantic deployment after review. A physical commit and a semantic activation are separate operations. If a CLI run reports “Physical run committed, semantic refresh held”, inspect status and resolve the semantic failure. Do not replay ingestion just to retry semantic activation.

Maximum age is in seconds since the physical report committed. Zero disables this additional limit. It does not measure source event latency. Expired, changed or unconfirmed reports cannot serve queries. Deploy with --follow again to retain tracking when updating policy. To restore a prior definition use a full revision listed for the product.

```sh
watermark semantic history returns_analytics
watermark semantic rollback returns_analytics --revision FULL_REVISION
```

Rollback creates another graph revision. It rechecks the prior definition and tracking policy against the current compatible report. It does not rewind DuckDB rows. Restore the matching physical model separately if its logic changed. The local JSON history is append-only by convention and rewritten on activation. Large deployments need durable transactional storage, retention and signed approvals.

## Scope and tests

The original registry above supports one additive measure per definition. Cross-product joins use the separate local bundle workflow below. Both paths keep operators in control of SQL. Neither supplies a remote registry, authenticated agent endpoint or LLM. The checksum detects accidental edits and does not authenticate a malicious writer. Treat the project directory and operator-selected executable as trusted. Certification and review remain operator responsibilities.

From the checkout run `.venv/bin/python -m unittest discover -s tests -p test_project.py -k semantic -k shared_catalog`. This exercises the real launcher, filters, named refusals, draft isolation, metadata discovery and invalidation on the next run. The optional Java path is a separate smoke test using the command above. The DuckDB connection uses the JDBC read-only property so another reporting process can hold a read connection. The adapter requires a nonempty output file even after a zero exit status. Keep warehouse writers separate from this demonstration.

## Adopt an existing warehouse

Run this complete exercise from the Watermark checkout after host setup. It leaves both the old view and its base table intact. The input is deliberately synthetic. Review ownership, column classification, example rows and rejections before using any generated contract.

```sh
export PATH="$PWD:$PATH"
python="$PWD/.venv/bin/python"
cd "$(mktemp -d)"
watermark init
"$python" - <<'PY'
import duckdb
with duckdb.connect("legacy.duckdb") as db:
    db.execute("CREATE TABLE feed AS SELECT * FROM (VALUES ('B',7),('A',3)) t(item_id,units)")
    db.execute("CREATE VIEW dashboard AS SELECT SUM(units) AS stock FROM feed")
PY
watermark semantic profile --database legacy.duckdb
watermark semantic adopt items --database legacy.duckdb --table feed --key item_id --owner ops --synthetic
cat pipelines/items/pipeline.yaml
watermark build items
watermark verify items
watermark run items
watermark verify items --env local
```

Profile examines local base tables and parses view definitions without evaluating those views. A unique column or matching identifier name is a candidate. A key may be unique by accident. A zero count of unmatched values applies only to this snapshot. Adoption requires a nonempty table, a string key, simple column names, strings and integers, and an explicit synthetic declaration. The snapshot reader holds a read-only transaction, sorts by key and encodes a bounded release using the CSV wire format. Nulls, type or column changes and oversized inputs hold publication. No intermediate author CSV is required. Choose immutable records here. Real changing facts need a separately agreed correction policy. Inspect `watermark status items` after a source change and review a new deployment before rerunning.

## Compile a metric bundle

Continue in the same temporary directory.

```sh
mkdir -p semantic/example
cat > semantic/example/products.yaml <<'YAML'
items: {key: item_id, entity: Item, owner: ops}
YAML
cat > semantic/example/inventory.sql <<'SQL'
-- Preserve one row per item.
SELECT item_id, units FROM refined_items
SQL
cat > semantic/example/bundle.yaml <<'YAML'
version: 1
models:
  inventory: {key: item_id, anchor: items, sources: [items], dimensions: [item_id]}
metrics:
  units: {model: inventory, owner: ops, unit: units, sum: units, description: Units per item}
  styles: {model: inventory, owner: ops, unit: styles, distinct: item_id, description: Different styles}
  average: {model: inventory, owner: ops, unit: units, ratio: [units, styles], description: Mean units per style}
YAML
watermark semantic compile example
watermark semantic measure example --metric average
watermark semantic measure example --metric units --group-by item_id --filter item_id=B
```

Expect 5 for the mean and 7 for B. The [compiler](../watermark_project/bundle.py) resolves only confirmed local publications with matching owners, keys and reviewed non-PII columns. Add a child declaration with `links: {item_id: items}` to check a total many-to-one relationship. Reference published tables as `refined_NAME` and earlier models as `model_NAME`. A model is a single restricted SELECT with declared inputs. The model key multiset must exactly equal the anchor product key multiset. Optional `latest` selects the anchor at its maximum snapshot field. Confirm that close is complete independently.

Primitive operators are `sum` and `distinct`. Use `add`, `difference` and `ratio` with lists of metrics at the same model grain. Division by zero returns SQL NULL. Display percentages by multiplying the returned fraction by 100. Names and dimensions are allowlisted. The single equality filter is bound as a value.

Inspect the returned folder under `.watermark/bundles/example/`. It contains a catalog with compiled SQL, metadata, SHACL shapes and R2RML. The [graph builder](../watermark_project/knowledge.py) infers transitive dependencies with OWL RL before SHACL validation. Each bundle revision covers its compiled catalog and pinned run IDs. Measurement rechecks the model and requires that revision to exist. Recompile after a source or definition changes. The bundle workflow does not auto-activate in the single-product registry or supply business approvals. Reconcile the result with an independent control before switching any dashboard.
