# adapters

Source readers, warehouse access and coding-worker integrations.

## Directory map

| Entry | Purpose |
|---|---|
| [__init__.py](__init__.py) | Reviewed adapters. The contract selects from this fixed set of local readers. |
| [codex_worker.py](codex_worker.py) | Request schema-constrained SQL proposals from a read-only Codex process. |
| [command_worker.py](command_worker.py) | Operator-selected JSON command adapter for model-generated SQL. |
| [csv_file.py](csv_file.py) | Read a complete delimited file with CSV quoting. Retention uses the original bytes. |
| [duckdb_analytics.py](duckdb_analytics.py) | Compile model SQL and execute analytical warehouse operations in DuckDB. |
| [publication.py](publication.py) | Match the latest refined receipt to its publication marker. |
| [pubsub.py](pubsub.py) | Read locally captured, newline-delimited Pub/Sub envelopes. |
| [records.py](records.py) | Expose the historical adapter API for the shared input validation rules. |
| [sqlite_snapshot.py](sqlite_snapshot.py) | Retain a logical snapshot of one ordinary local SQLite table. |
| [ontop.py](ontop.py) | Run a bounded virtual RDF query using DuckDB JDBC. |
| [duckdb_snapshot.py](duckdb_snapshot.py) | Profile and freeze a local DuckDB table without changing the source. |
