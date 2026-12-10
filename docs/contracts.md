# Pipeline contract v1

An approved contract defines the meaning of a source row, what one published row represents and worked examples of the expected result. Start with the [equipment contract](../examples/golden/equipment/contract.json). Register it under its own ID in an empty workspace. A new pipeline adds a contract and three SQL files. The controller, verifier and input readers are shared.

| Field | Meaning |
|---|---|
| `version`, `id` | Use integer 1 and a unique lowercase identifier of at most 63 characters, beginning with a letter. Single underscores can separate groups of letters and digits. |
| `source` | Choose `{"kind":"csv"}`, `{"kind":"sqlite","table":"readings"}` or `{"kind":"pubsub"}`. |
| `columns`, `key` | Ordered input columns and a nonempty list of fields identifying one immutable source fact. Repeated identical facts collapse in trusted. Different values for the same key hold publication. |
| `intent` | Describe the measure, units, filters, grouping and interpretation of empty inputs in language a reviewer can check. |
| `output.columns`, `output.key` | Ordered published fields and the combination identifying one output row. The runtime checks schema, required values and grain. |
| `cases` | Each named case starts with a fresh database. Supply one or more `deliveries` of positional rows and the independently agreed final `expected` rows. Input and output positions follow their respective column declaration order. Expected row ordering is immaterial. |

Every field is required. Use JSON strings for VARCHAR and canonical YYYY-MM-DD dates, JSON integers for signed 64-bit BIGINT, and JSON booleans for BOOLEAN in fixtures. Empty text is a value. Source headers must match the declared field names. CSV and SQLite map by column name. Each simulated Pub/Sub line contains a nonempty string `message_id` and a `data` object with the input fields. Transport message IDs can change across redeliveries, so identity comes from the contract key.

## What the verifier can establish

| Question | Evidence |
|---|---|
| Did each layer read its approved predecessor? | The query planner parses all three queries and resolves physical table references, including inside common table expressions. |
| Are facts complete and replay-safe? | Compare all trusted values and multiplicities to distinct typed inputs. Deliver reordered batches and replay an existing batch. |
| Is the business transformation correct on the approved cases? | An independent reader compares the analyst-facing table with the expected keyed rows and types. A valid SQL query and a matching row count alone cannot establish this. |
| Can a rejected delivery replace the analyst's last result? | Verify malformed input and, when applicable, conflicting facts. Inspect retained input and the last committed publication. |
| What if the process dies during publication? | Kill a child process before commit, open the database separately, compare contents and transaction markers, then retry. |

Use examples that distinguish plausible implementations. For a maximum, include an earlier high value followed by a lower one. For a count, use two different keys with equal measurements and replay one. Add an explicit empty case when empty-output behavior matters.

## Extension boundaries

The contract owns input identity and output grain. Source readers provide captured bytes and typed rows. Raw is factory-owned. Pipeline SQL implements trusted, refined and publish. The local execution engine owns DuckDB transactions and the publication marker. The controller takes SQL proposals from the coding worker and delegates acceptance to a separate process using its approved bundle.

Version 1 handles bounded local deliveries and rebuilds the derived layers from accumulated raw history. A SQLite delivery is a full snapshot interpreted as additional immutable facts. A deletion from a later snapshot does not retract a previously received fact. A conflicting key stays in raw and holds subsequent publications. Updating facts, resolving conflicts, consuming a live broker, enforcing a lateness or freshness budget, and switching analytical databases require explicit extensions. Establish throughput and memory limits with representative data before relying on this path at a given scale.
