"""Execute the approved contract against a local delivery in DuckDB."""
from itertools import islice
from pathlib import Path

import duckdb
import sqlglot
from sqlglot import exp
from sqlglot.optimizer.scope import traverse_scope

import adapters
from harness.contracts import modules, validate
from harness.telemetry import DeliveryTrace, fingerprint

ROOT = Path(__file__).resolve().parents[1]

# Candidate SQL has a small analytical vocabulary. Unknown/dynamic functions
# cannot open another relation, change session settings, or mutate a sequence.
ANALYTICAL_FUNCTIONS = frozenset("""
    ABS ANY_VALUE APPROX_DISTINCT ARG_MAX ARG_MIN AVG BOOL_AND BOOL_OR CASE CAST
    CEIL COALESCE CONCAT CONCAT_WS COUNT COUNT_IF CURRENT_DATE DATE DATE_ADD
    DATE_DIFF DATE_SUB DATE_TRUNC DENSE_RANK EXTRACT FIRST FIRST_VALUE FLOOR
    GREATEST IF LAG LAST LAST_VALUE LEAD LEAST LENGTH LOGICAL_AND LOGICAL_OR
    LOWER MAX MEDIAN MIN MOD MONTH NULLIF RANK ROUND ROW_NUMBER STRFTIME
    SUBSTRING SUM TIME_TO_STR TIMESTAMP_TRUNC TRIM TRY_CAST UPPER YEAR
""".split())


class QualityError(ValueError):
    def __init__(self, message, rule="data_quality", **facts):
        super().__init__(message)
        self.diagnostic = {"rule": rule, **facts}


def quote(name):
    return '"' + name.replace('"', '""') + '"'


def load_queries(candidate, contract):
    validate(contract)
    specs = modules(contract)
    pipeline = contract["id"]
    inputs = {f"trusted_{pipeline}": f"raw_{pipeline}",
              f"refined_{pipeline}": f"trusted_{pipeline}",
              f"published_{pipeline}": f"refined_{pipeline}"}
    root = Path(candidate).resolve()
    queries = {}
    for output, expected in inputs.items():
        path = (root / specs[output]).resolve()
        if root not in path.parents:
            raise ValueError(f"{output} module is outside the candidate")
        statements = sqlglot.parse(path.read_text(encoding="utf-8"), read="duckdb")
        if len(statements) != 1 or not isinstance(statements[0], exp.Select):
            raise ValueError(f"{output} must be a single SELECT")
        query = statements[0]
        if query.find(exp.Into) or any(w.args.get("recursive") for w in query.find_all(exp.With)):
            raise ValueError(f"{output} requires a read-only, nonrecursive query")
        for function in query.find_all(exp.Func):
            name = function.name.upper() if isinstance(function, exp.Anonymous) else function.sql_name()
            if name not in ANALYTICAL_FUNCTIONS:
                raise ValueError(f"{output} uses an unsupported function: {name}")
        tables = [source for scope in traverse_scope(query)
                  for _, source in scope.selected_sources.values() if isinstance(source, exp.Table)]
        if ({table.name for table in tables} != {expected} or
                any(table.db or table.catalog or not isinstance(table.this, exp.Identifier)
                    for table in tables)):
            raise ValueError(f"{output} must read only {expected}")
        # Execute the same parsed statement used to check dependencies.
        queries[output] = query.sql(dialect="duckdb", comments=False)
    return queries


def connect(db):
    return duckdb.connect(str(db), config={
        "enable_external_access": "false", "threads": "1", "memory_limit": "256MB",
        "allow_unsigned_extensions": "false", "lock_configuration": "true",
    })


def scalar(con, sql):
    return con.execute(sql).fetchone()[0]


def schema(con, table, columns):
    actual = [(r[0], r[1]) for r in con.execute(f"DESCRIBE {table}").fetchall()]
    if actual != list(columns.items()):
        raise QualityError(f"{table} schema differs from approved columns and types: {actual}",
                           "output_schema")


def count_rows(con, table):
    return scalar(con, f"SELECT count(*) FROM {table}")


def different(con, left, right):
    # EXCEPT ALL preserves duplicates, so counts and values are checked together.
    return scalar(con, f"""SELECT EXISTS(
        (SELECT * FROM {left} EXCEPT ALL SELECT * FROM {right})
        UNION ALL
        (SELECT * FROM {right} EXCEPT ALL SELECT * FROM {left}))""")


def duplicate_key(con, table, key):
    group = ", ".join(quote(c) for c in key)
    return scalar(con, f"SELECT EXISTS(SELECT 1 FROM {table} GROUP BY {group} HAVING count(*) > 1)")


def verify_output(con, table, output):
    columns = output["columns"]
    schema(con, table, columns)
    nulls = " OR ".join(f"{quote(column)} IS NULL" for column in columns)
    if scalar(con, f"SELECT EXISTS(SELECT 1 FROM {table} WHERE {nulls})"):
        raise QualityError(f"Required output is null in {table}", "output_null")
    if duplicate_key(con, table, output["key"]):
        raise QualityError(f"{table} has multiple rows for an output key", "output_grain")
    return count_rows(con, table)


def run_delivery(db, source, candidate, contract, before_commit=None):
    trace = DeliveryTrace(db, source, pipeline=contract.get("id"))
    committed = False
    try:
        with trace.step("plan") as metrics:
            queries = load_queries(candidate, contract)
            metrics["model_revision"] = fingerprint(queries)
        name = contract["id"]
        raw, trusted, refined, published = [quote(f"{layer}_{name}") for layer in
                                            ("raw", "trusted", "refined", "published")]
        landed = quote(f"landed_{name}")
        columns = contract["columns"]
        with connect(db) as con:
            with trace.step("land") as metrics:
                payload = adapters.capture(source, contract["source"])
                con.execute(f"CREATE TABLE IF NOT EXISTS {landed} "
                            "(delivery_id UUID PRIMARY KEY, source_name VARCHAR, payload BLOB)")
                con.execute(f"INSERT INTO {landed} VALUES (?, ?, ?)", [trace.id, source.name, payload])
                metrics.update(source_bytes=len(payload), retained=True)
            with trace.step("raw") as metrics:
                fields = ", ".join(f"{quote(column)} {kind} NOT NULL" for column, kind in columns.items())
                con.begin()
                con.execute(f"CREATE TABLE IF NOT EXISTS {raw} ({fields})")
                schema(con, raw, columns)
                parsed = adapters.rows(payload, contract)
                insert = f"INSERT INTO {raw} VALUES ({', '.join('?' for _ in columns)})"
                delivered = 0
                while True:
                    batch = list(islice(parsed, 1024))
                    if not batch:
                        break
                    con.executemany(insert, batch)
                    delivered += len(batch)
                total = count_rows(con, raw)
                con.commit()
                metrics.update(delivery_rows=delivered, total_raw_rows=total)
            con.begin()
            with trace.step("trusted") as metrics:
                expected = f"(SELECT DISTINCT * FROM {raw})"
                if duplicate_key(con, expected, contract["key"]):
                    raise QualityError("Conflicting facts for an immutable source key; publication held",
                                       "key_conflict")
                con.execute(f"CREATE OR REPLACE TABLE {trusted} AS " + queries[f"trusted_{name}"])
                schema(con, trusted, columns)
                expected_count = count_rows(con, expected)
                actual_count = count_rows(con, trusted)
                metrics.update(expected_rows=expected_count, actual_rows=actual_count,
                               replayed_rows_across_deliveries=total-expected_count)
                if different(con, trusted, expected):
                    raise QualityError(f"Trusted facts differ from distinct source rows "
                                       f"(expected {expected_count}, got {actual_count})", "trusted_identity")
            with trace.step("refined") as metrics:
                con.execute(f"CREATE OR REPLACE TABLE {refined} AS " + queries[f"refined_{name}"])
                metrics["actual_rows"] = verify_output(con, refined, contract["output"])
            with trace.step("publish") as metrics:
                con.execute(f"CREATE OR REPLACE TABLE {published} AS " + queries[f"published_{name}"])
                metrics["actual_rows"] = verify_output(con, published, contract["output"])
                if different(con, published, refined):
                    raise QualityError("Published facts differ from the refined output", "publication_identity")
                con.execute("CREATE TABLE IF NOT EXISTS pipeline_publications "
                            "(run_id UUID PRIMARY KEY, published_at TIMESTAMPTZ, row_count BIGINT, "
                            "pipeline_id VARCHAR)")
                con.execute("INSERT INTO pipeline_publications VALUES (?, current_timestamp, ?, ?)",
                            [trace.id, metrics["actual_rows"], name])
                if before_commit:
                    before_commit()
                con.commit()
                committed = True
        trace.mark("finished", publication="committed")
        return trace.id
    except Exception as exc:
        exc.pipeline_run = trace.id
        trace.mark("failed", publication="committed" if committed else "not_committed",
                   error_type=type(exc).__name__)
        raise


def reconcile_publication(database, runs):
    """A process may commit DuckDB and die before emitting the final trace event."""
    unresolved = [run for run in runs if run["publication"] == "unconfirmed"]
    if not unresolved or not database.is_file():
        return
    try:
        with duckdb.connect(str(database), read_only=True) as reader:
            exists = scalar(reader, "SELECT count(*) FROM information_schema.tables "
                                    "WHERE table_schema='main' AND table_name='pipeline_publications'")
            for run in unresolved:
                marker = exists and reader.execute(
                    "SELECT count(*) FROM pipeline_publications WHERE run_id=?", [run["run"]]
                ).fetchone()[0]
                if marker:
                    run.update(publication="committed", evidence="DuckDB transaction marker")
                else:
                    run["evidence"] = "No committed publication marker observed"
    except duckdb.Error:
        for run in unresolved:
            run["evidence"] = "Publication marker unavailable"
