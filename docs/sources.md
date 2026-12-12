# Local source adapters

A delivery is one file or one consistent table snapshot submitted through `ingest`. An input record is one fact inside that delivery. The contract key establishes which records across deliveries refer to the same fact. The generated SQL sees typed columns in declaration order across supported input formats.

| Source | What to pass to ingest | What lands before decoding | Source-specific behavior |
|---|---|---|---|
| CSV | UTF-8 file with a named header | Original bytes | Supports a UTF-8 BOM, quoted fields and reordered headers. A missing, extra or repeated header fails the shape check. A header-only file is an empty delivery. |
| TSV | UTF-8 tab-separated file with a named header | Original bytes | Use `source.kind: tsv`. CSV quoting and header rules apply. The file suffix for watched inputs is `.tsv`. |
| SQLite | A local SQLite database and an ordinary table named in the contract | A logical snapshot of the selected table | Opens a read-only transaction and reads every row. A database path, table name, snapshot and source key have distinct meanings. Missing tables and views cannot be captured as table deliveries. |
| Simulated Pub/Sub | UTF-8 NDJSON with one envelope per line | Original bytes | Each envelope has a nonempty string message ID and a data object. Transport retries can have a different message ID for the same business fact. There is no network broker, acknowledgement or subscription cursor. |

The raw stage retains the captured payload in `watermark_state.deliveries`. Once decoding and type checks succeed, the entire batch appends to `raw_<id>`. A bad row rolls back that raw batch. Trusted identity and publication checks happen afterward. A typed event that conflicts with the same immutable key can be retained in raw while the last successful publication remains visible. After a conflict, further retries against that history still encounter the conflict.

Name a SQLite source schema `source.sql` or use the suffix `.sqlite.sql` for other SQLite scripts. The repository formatter selects the SQLite dialect for these names and DuckDB for other SQL files. Begin each SQL file with a comment describing what it creates, computes or checks.

## Scheduled incremental SQLite sources

The [store returns example](../demo/store_returns/README.md) captures changes from the store's transactional outbox each hour. The source owns current records, change IDs and log retention. Watermark opens the source read-only, freezes a batch for the delivery, and acknowledges its high cursor after raw commits. A replay uses the frozen batch. An empty successful poll records the cursor, while an unavailable source records a failure. An expired consumer cursor requires reconciliation with the source owner.

A [project](projects.md) selects this mode with `input: outbox`. Use `source.table` for the change log. Override the producer's object names in the raw stage when they differ from the defaults below. Only SQL identifiers are permitted.

```yaml
stages:
  raw:
    outbox:
      state_table: return_feed_state
      current_table: return_lines
      cursor: change_id
      captured_at: captured_at
```

The state table provides one row with `singleton = 1` and a nonnegative `retention_floor`. The current table supplies the complete bootstrap if old log rows have expired before the first poll. The cursor orders changes. The timestamp records when each change entered the log. An optional positive `batch_size` bounds the number of changes per incremental pull. Omit that setting when `source_control` compares the report to all current producer totals. Those totals require a complete drain.

## Try each source with the same business rule

The [equipment CSV](../demo/equipment/input.csv) contains two north readings of 12 °C and one south reading of −1 °C. The two north readings have distinct IDs. The [approved contract](../demo/equipment/contracts/equipment/contract.yaml) defines the same result regardless of source encoding. The snippet below creates equivalent SQLite and simulated Pub/Sub inputs and selects the corresponding adapter in two copies of the contract. Run from the factory checkout.

```sh
work=$(mktemp -d)
.venv/bin/python - "$work" <<'PY'
from harness.contracts import read_contract
from harness.metadata import yaml_text

import csv
import json
import sqlite3
import sys
from pathlib import Path

folder = Path(sys.argv[1])
example = Path("demo/equipment")
contract = read_contract(example / "contracts/equipment/contract.yaml")
with (example / "input.csv").open(newline="") as stream:
    readings = list(csv.DictReader(stream))
for reading in readings:
    reading["temperature"] = int(reading["temperature"])

with sqlite3.connect(folder / "observations.sqlite") as database:
    database.execute("CREATE TABLE readings (reading_id TEXT, site TEXT, temperature INTEGER)")
    database.executemany(
        "INSERT INTO readings VALUES (:reading_id, :site, :temperature)", readings
    )

with (folder / "messages.ndjson").open("w") as stream:
    for number, reading in enumerate(readings, 1):
        envelope = {"message_id": str(number), "data": reading}
        print(json.dumps(envelope), file=stream)

for kind in ("sqlite", "pubsub"):
    source = {"kind": kind}
    if kind == "sqlite":
        source["table"] = "readings"
    (folder / (kind + ".yaml")).write_text(yaml_text(dict(contract, source=source)))
PY
./pipe --workspace "$work/snapshot" build equipment --contract "$work/sqlite.yaml"
./pipe --workspace "$work/snapshot" ingest equipment "$work/observations.sqlite" "$work/snapshot.duckdb"
./pipe --workspace "$work/messages" build equipment --contract "$work/pubsub.yaml"
./pipe --workspace "$work/messages" ingest equipment "$work/messages.ndjson" "$work/messages.duckdb"
```

Each refined table should contain north with two readings and peak 12, and south with one reading and peak −1. Ingest the same source again. Raw grows by three rows and the published values stay the same. Use different workspaces when trying different approved contracts under the same ID. The [operations guide](operations.md) explains how to read the stage counts.

## Types, ordering and capacity

Case fixtures use native JSON types. Input adapters also recognize signed base-10 integers, canonical ISO dates and true/false or 1/0 as supported by the shared decoder. VARCHAR preserves whitespace and empty strings. Every field must be present. SQLite NULL and JSON null fail the required type check.

The factory captures a complete delivery in memory. It inserts typed rows in batches of 1,024 within one raw transaction. Derived stages rebuild from accumulated raw history. This makes small local replays simple to audit. Select a chunking, retention and conflict-resolution policy before extending the factory to large or mutable sources. The [architecture guide](architecture.md) identifies the reader, warehouse and verification changes for a new source type.
