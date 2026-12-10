# Pipeline contracts

An approved contract defines the meaning of a source row, what one result row represents and worked examples of the expected result. Start with the [equipment contract](../examples/golden/equipment/contracts/equipment/contract.yaml). Register it under its own ID in an empty workspace. Version 2 registers a raw, trusted and refined product for each pipeline. The refined table contains the agreed result.

| Field | Meaning |
|---|---|
| `version`, `id` | Use integer 2 for a layer product and a unique lowercase identifier of at most 63 characters, beginning with a letter. Single underscores can separate groups of letters and digits. |
| `source` | Choose `{"kind":"csv"}`, `{"kind":"sqlite","table":"readings"}` or `{"kind":"pubsub"}`. |
| `columns`, `key` | Ordered input columns and a nonempty list of fields identifying one immutable source fact. Repeated identical facts collapse in trusted. Different values for the same key hold publication. |
| `intent` | Describe the measure, units, filters, grouping and interpretation of empty inputs in language a reviewer can check. |
| `output.columns`, `output.key` | Ordered result fields and the combination identifying one output row. The runtime checks schema, required values and grain. |
| `cases` | Each named case starts with a fresh database. Supply one or more `deliveries` of positional rows and the independently agreed final `expected` rows. Input and output positions follow their respective column declaration order. Expected row ordering is immaterial. |

Author contracts and manifests in YAML. Each listed field is required. Use integer literals for BIGINT and true or false for BOOLEAN. Quote ISO dates, numeric-looking strings, and strings such as "yes" or "on" to preserve their text type. Comments are welcome. Duplicate mapping keys and YAML aliases fail validation. Existing JSON contracts and manifests remain readable. New registrations write YAML. A workspace must contain a single definition for each contract and manifest. Empty text is a value. Source headers must match the declared field names. CSV and SQLite map by column name. Each simulated Pub/Sub line contains a nonempty string `message_id` and a `data` object with the input fields. Transport message IDs can change across redeliveries, so identity comes from the contract key.

## Find and edit a version 2 product

Start at `pipelines/manifests/NAME.yaml`. Its contract and layer paths resolve from the workspace root. Each layer’s `layer.yaml` names its physical relation, input relation, Airflow DAG ID, schedule, and four adjacent files. File references inside `layer.yaml` resolve from its own directory. The [equipment index](../examples/golden/equipment/pipelines/manifests/equipment.yaml) and [trusted product](../examples/golden/equipment/pipelines/trusted/equipment/layer.yaml) show both levels.

| Layer folder | Input and transformation | Schedule |
|---|---|---|
| `pipelines/raw/NAME/` | Read typed `incoming_NAME` and append every occurrence to `raw_NAME`. The generated SELECT projects columns in input order. | Daily at midnight UTC |
| `pipelines/trusted/NAME/` | Read `raw_NAME` and return one row per immutable input fact in `trusted_NAME`. | After successful raw processing |
| `pipelines/refined/NAME/` | Read `trusted_NAME` and produce the approved keyed result in `refined_NAME`. | After successful trusted processing |

Open a layer's `ddl.sql` for its table definition, `transform.sql` for its SELECT, `checks.sql` for the query returning failing rows, and `dag.py` for its Airflow entry point. Raw permits repeated deliveries. Trusted and refined checks also flag duplicate keys. Registration writes the factory definitions and the controller requests the trusted and refined transformations from the coding worker if they are missing. The verifier runs those two proposals together with the exact approved product files. A passing receipt allows the controller to install the transforms.

Version 1 contracts keep the legacy model paths `pipelines/{trusted,refined,publish}/NAME.sql`, the shared ingestion DAG and the `published_NAME` result. A workspace’s registered version is part of its approved contract.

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
