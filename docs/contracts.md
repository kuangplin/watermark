# Pipeline contracts

In a [project](projects.md#what-you-edit), use these version 2 fields in `pipeline.yaml` and move the case and rejection lists to the two files under `tests/`. The compiler adds them back to the contract below before validation.

An approved contract defines the meaning of a source row, what one result row represents and worked examples of the expected result. Start with the [equipment contract](../demo/equipment/contracts/equipment/contract.yaml). Register it under its own ID in an empty workspace. Version 2 registers a raw, trusted and refined product for each pipeline. The refined table contains the agreed result.

To trace a validation error, open [validate in harness/contracts.py](../harness/contracts.py). Read the calls in order. `validate_source` checks where the rows come from. `validate_input` checks their fields, timing and correction rules. `validate_output` checks the report shape. `validate_cases` returns the names of approved examples so `validate_rejections` can check which prior result each failure must preserve.

| Field | Meaning |
|---|---|
| `version`, `id` | Use integer 2 for a layer product and a unique lowercase identifier of at most 63 characters, beginning with a letter. Single underscores can separate groups of letters and digits. |
| `source` | Choose `{"kind":"csv"}`, `{"kind":"tsv"}`, `{"kind":"sqlite","table":"readings"}`, `{"kind":"pubsub"}` or a [pipeline dependency](#consume-an-upstream-layer). |
| `columns`, `key` | Ordered input columns and a nonempty list of fields identifying one source fact. With the default immutable policy, repeated identical facts collapse in trusted. Different values for the same key hold publication. |
| `intent` | Describe the measure, units, filters, grouping and interpretation of empty inputs in language a reviewer can check. |
| `output.columns`, `output.key` | Ordered result fields and the combination identifying one output row. The runtime checks schema, required values and grain. |
| `cases` | Each named case starts with a fresh database. Supply one or more `deliveries` of positional rows and the independently agreed final `expected` rows. Input and output positions follow their respective column declaration order. Expected row ordering is immaterial. |

Author contracts and manifests in YAML. Each listed field is required. Use integer literals for BIGINT and true or false for BOOLEAN. Quote ISO dates, numeric-looking strings, and strings such as "yes" or "on" to preserve their text type. Comments are welcome. Duplicate mapping keys and YAML aliases fail validation. Existing JSON contracts and manifests remain readable. New registrations write YAML. A workspace must contain a single definition for each contract and manifest. Empty text is a value. Source headers must match the declared field names. CSV, TSV and SQLite map by column name. Each simulated Pub/Sub line contains a nonempty string `message_id` and a `data` object with the input fields. Transport message IDs can change across redeliveries, so identity comes from the contract key.

The optional `corrections` mapping names the revision and update-time columns. Trusted chooses the highest revision per key and uses the latest source update time to break ties. Different payloads tied on both fields reject the delivery. The [store returns contract](../demo/store_returns/contracts/store_returns/contract.yaml) includes exact output examples and named rejection cases. Its optional `schedule` selects hourly Eastern capture. The contract checks that the five-field cron expression produces a scheduled interval and that the timezone names an IANA zone.

## Product tags and column PII

Use optional `tags` for product-level discovery labels, such as `[retail, returns]`. Tags must be unique, begin with a lowercase letter and use lowercase letters or digits, with single hyphens or underscores as separators. The maximum length is 63 characters. These tags do not change Airflow tags or alert routing. Use optional `governance: {owner: retail-data, criticality: P3}` for the accountable team and a priority from `P1` (highest) through `P4` (lowest). No ownership or priority is assumed for contracts without governance metadata.

Run `./pipe --workspace DIR list --metadata` to see tags, owner, criticality and `contains_pii`. The PII summary is derived from the declared input and refined columns. It is `true` if any column is PII, `false` only when all are classified non-PII, and `null` when no PII is declared but some classifications remain unknown. Do not set it manually. It is not a scan of live records.

Use optional `column_metadata` alongside the input `columns`, and `output.column_metadata` for the refined columns. Each annotation names a declared column and requires a nonempty `description`. Keep descriptions free of real row values. Add an optional explicit `pii` classification, or supply a `pii_basis` to derive it:

| Basis | Classification |
|---|---|
| `direct_identifier` | `pii` |
| `indirect_identifier` | `pii` |
| `reviewed_non_identifying` | `non_pii` |
| `unknown` | `unclassified` |

If both fields are present they must agree. A description alone does not make a column safe.

| Classification | Meaning |
|---|---|
| `pii` | The column identifies a person directly or is known to be linkable to an individual. |
| `non_pii` | It has been reviewed in this product's context and does not identify a person. |
| `unclassified` | The column has not been reviewed or linkability is uncertain. An omitted annotation also means unclassified. |

The [store returns contract](../demo/store_returns/contracts/store_returns/contract.yaml) shows input and output annotations. Review output columns independently: transforming or renaming a value does not by itself remove identifiability. Existing contracts without these fields remain valid. This version validates and stores descriptions only. It does not infer lineage, mask values, or restrict access. Continue to use synthetic acceptance fixtures, because the coding worker may receive the contract and its examples.

## Consume an upstream layer

Register the upstream product in the same workspace first. A downstream contract can declare one explicit upstream input:

```yaml
source:
  kind: pipeline
  product: store_returns
  layer: refined
```

Use `trusted` for the upstream input grain or `refined` for its published output grain. Downstream columns must use the upstream names and types and preserve its full key. Registration and ingestion reject missing products and dependency cycles. A downstream `non_pii` annotation cannot downgrade a protected or unclassified column on the selected snapshot; a snapshot with no recorded classification is unclassified. A verified downstream example uses synthetic rows of the declared upstream shape, not live data.

Run `./pipe ingest-upstream NAME DATABASE --upstream-run RUN_UUID` against the same local warehouse. Watermark reads the chosen committed layer snapshot, never the rolling public table, and exposes its product, layer, delivery, release, and run in the downstream run journal. A refined snapshot must have published successfully; a trusted snapshot can be used before refined runs. Repeating the same selection resumes the same delivery. These deliveries retain the existing append/dedup and correction policy; absence does not retract a prior fact, and changed values require the approved correction columns or a separate rebuild. This version has no Airflow trigger, automatic latest-run selection, cross-warehouse reads, or multi-partition coverage.

## Find and edit a version 2 product

Start at `pipelines/manifests/NAME.yaml`. Its contract and layer paths resolve from the workspace root. Each layer’s `layer.yaml` names its physical relation, input relation, Airflow DAG ID, schedule, and four adjacent files. File references inside `layer.yaml` resolve from its own directory. The [equipment index](../demo/equipment/pipelines/manifests/equipment.yaml) and [trusted product](../demo/equipment/pipelines/trusted/equipment/layer.yaml) show both levels.

| Layer folder | Input and transformation | Schedule |
|---|---|---|
| `pipelines/raw/NAME/` | Read typed `incoming_NAME` and append every occurrence to `raw_NAME`. The generated SELECT projects columns in input order. | Contract schedule, default midnight UTC |
| `pipelines/trusted/NAME/` | Read `raw_NAME` and return one accepted row per input key in `trusted_NAME`. | After successful raw processing |
| `pipelines/refined/NAME/` | Read `trusted_NAME` and produce the approved keyed result in `refined_NAME`. | After successful trusted processing |

Open a layer's `ddl.sql` for its table definition, `transform.sql` for its SELECT, `checks.sql` for the query returning failing rows, and `dag.py` for its Airflow entry point. Raw permits repeated deliveries. Trusted and refined checks also flag duplicate keys. Registration writes the factory definitions and the controller requests the trusted and refined transformations from the coding worker if they are missing. The verifier runs those two proposals together with the exact approved product files. A passing receipt allows the controller to install the transforms.

### Layer quality rules

In each layer’s `layer.yaml`, declare every column in `schema` using its contract name and type. Set `required: true` to reject nulls or `required: false` to allow them. The declared columns must still appear in the result, including nullable columns. The key columns are required. Existing products that omit the schema retain the all-required default.

The optional `custom_checks` list accepts zero or more independently named checks. For example, these entries belong to the equipment refined layer:

```yaml
schema:
  site: {type: VARCHAR, required: true}
  reading_count: {type: BIGINT, required: true}
  peak_temp: {type: BIGINT, required: true}
custom_checks:
  - name: positive_reading_count
    sql: checks/positive_reading_count.sql
```

Begin each SQL file with a purpose comment. Write each rule as one read-only DuckDB SELECT returning the violating rows. This example flags a site summary with a nonpositive count:

```sql
-- Flag sites with no readings in the published summary.
SELECT site
FROM refined_equipment
WHERE reading_count < 1;
```

The query can read its own layer and its immediate predecessor for the bound delivery. A nonzero result fails the stage before commit. The named operation in Activity logs gives the violation count. Edit layer metadata and author SQL before starting a build so the independent verifier and scheduler pin the same rules. A changed rule requires fresh verification. Run `./pipe --workspace DIR check NAME` and `./pipe --workspace DIR verify NAME` to check the configured product.


## What the verifier can establish

| Question | Evidence |
|---|---|
| Did each layer read its approved predecessor? | The query planner parses the transformations and resolves physical table references, including inside common table expressions. |
| Are facts complete and replay-safe? | Compare all trusted values and multiplicities to distinct typed inputs. Deliver reordered batches and replay an existing batch. |
| Is the business transformation correct on the approved cases? | An independent reader compares the analyst-facing table with the expected keyed rows and types. A valid SQL query and a matching row count alone cannot establish this. |
| Can a rejected delivery replace the analyst's last result? | Verify malformed input and, when applicable, conflicting facts. Inspect retained input and the last committed publication. |
| What if the process dies during publication? | Kill a child process before commit, open the database separately, compare contents and transaction markers, then retry. |

Use examples that distinguish plausible implementations. For a maximum, include an earlier high value followed by a lower one. For a count, use two different keys with equal measurements and replay one. Add an explicit empty case when empty-output behavior matters.

## Extension boundaries

The contract owns input identity and output grain. Source readers provide captured bytes and typed rows. Each version 2 product defines its own schema, SQL checks, transformation and schedule. The factory generates the raw transformation. The worker authors trusted and refined SQL. The local execution engine owns DuckDB transactions and the publication marker. The controller takes SQL proposals from the coding worker and delegates acceptance to a separate process using its approved bundle.

The available adapters handle bounded local deliveries. A SQLite delivery is a full snapshot interpreted as additional immutable facts. A deletion from a later snapshot does not retract a previously received fact. A conflicting key stays in raw and holds subsequent publications. Updating facts, resolving conflicts, consuming a live broker, enforcing a lateness or freshness budget, and switching analytical databases require explicit extensions. Establish throughput and memory limits with representative data before relying on this path at a given scale.


## Prove an expected rejection

A contract may declare `rejections`. Each fixture names a passing case as its baseline, then supplies one typed delivery that should violate a named check at a specific layer. Choose data that can actually reach that rule. For example, a returns product with a trusted rule named `positive_quantity` might declare the following fixture, with rows in that product’s input column order.

```yaml
rejections:
  - name: reject a negative return quantity
    baseline: two distinct returns
    delivery: [[Downtown, 103, -1]]
    stage: trusted
    check: positive_quantity
```

The verifier establishes the baseline report first. It confirms the named failure using the delivery journal, then checks the refined rows and publication markers still match the baseline. An unexpected success or a different failure fails acceptance.

### Airflow retries by layer

Each product layer may declare a retry policy in its own `layer.yaml`. The release installer embeds the verified settings in that layer's Airflow DAG. For example:

```yaml
retry:
  count: 3
  delay_seconds: 30
  exponential_backoff: true
```

Each field is optional. Defaults are two retries after the initial attempt, a 20-second delay and fixed spacing. Zero retries gives one attempt. Both execution and successor-trigger tasks inherit the layer policy. The successor still requires upstream success and receives the original delivery token.

### Independent totals for a live SQLite outbox

Declare a producer-owned relation on the raw layer to compare the full candidate with source totals at the same cutoff.

```yaml
source_control:
  relation: return_totals
  partition: store
  required: [Downtown, Uptown]
```

Use a table or view with the declared output columns. The required list names string values that must occur in the partition column of this full relation. The reader normalizes the selected fields to the output schema and hashes the sorted rows, including duplicate counts. Full source totals require draining through the observed cursor. A snapshot of the current source cannot establish totals for an earlier partial batch. This policy applies to scheduled live SQLite releases. Local fixture verification and file ingestion have no independent producer connection. See [the returns pilot](../demo/store_returns/README.md).

### File arrival and completion deadlines

On a product contract or an individual layer, `sla: {deadline_seconds: 900}` sets a completion objective relative to the scheduled interval end. Each layer records its own completion. A product deadline uses the first confirmed read of that interval’s committed publication. A superseded attempt cannot satisfy that deadline. Missing the objective raises an incident, and subsequent completion records recovery.

For a raw file source, declare an arrival deadline separately in its layer YAML:

```yaml
file_watch:
  pattern: equipment-%Y%m%d.csv
  deadline_seconds: 300
  on_late: wait
```

A producer writes a temporary file and atomically renames it to the final basename in `$WATERMARK_DATA/inbox/<product>/`. The pattern uses the scheduled interval end in UTC. Choose enough date and time fields to distinguish each scheduled delivery. The default `wait` keeps the interval eligible after it is late. Set `fail` for a hard cutoff. The watcher can only attest to an arrival it observed. An immutable captured copy supplies subsequent retries. SQLite outbox sources use their checkpoint route.

The monitor runs independently of DAG tasks. On first enrollment it watches the latest scheduled boundary, then tracks subsequent intervals across restarts. See [incident delivery](alerts.md) for local records, channel settings and delivery guarantees.

Airflow runs one active interval per layer DAG. An indefinitely waiting raw interval can delay later raw runs for that product. The independent monitor still tracks their deadlines. Airflow uses catchup disabled, so review missed intervals explicitly when recovering an extended scheduling outage.

<!-- watermark:interface:start -->
## Contract field reference

| Object | Required fields | Optional fields |
|---|---|---|
| `case` | `deliveries`, `expected`, `name` | None |
| `column annotation` | `description` | `pii`, `pii_basis` |
| `contract` | `cases`, `columns`, `id`, `intent`, `key`, `output`, `source`, `version` | `column_metadata`, `corrections`, `governance`, `rejections`, `schedule`, `sla`, `tags` |
| `corrections` | `revision`, `updated_at` | None |
| `governance` | `criticality`, `owner` | None |
| `output` | `columns`, `key` | `column_metadata` |
| `rejection` | `baseline`, `check`, `delivery`, `name`, `stage` | None |
| `schedule` | `cron`, `timezone` | None |
| `sla` | `deadline_seconds` | None |
| `source` | `kind` | `layer`, `product`, `table` |

Column types are `BIGINT`, `BOOLEAN`, `DATE`, `VARCHAR`.
<!-- watermark:interface:end -->
