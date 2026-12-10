"""Compile model SQL and execute analytical warehouse operations in DuckDB."""
from contextlib import contextmanager
from itertools import islice
from pathlib import Path

import duckdb
import sqlglot
from sqlglot import exp
from sqlglot.optimizer.scope import traverse_scope

from factory_core.execution import ModelPlan, QualityError, RawCounts, TrustedCounts
from harness.contracts import model_inputs, modules, validate
from harness.layout import layout, read_artifacts
from harness.telemetry import fingerprint

# Candidate SQL has a small analytical vocabulary. Unknown/dynamic functions
# cannot open another relation, change session settings, or mutate a sequence.
ANALYTICAL_FUNCTIONS = frozenset("""
    ABS AND ANY_VALUE APPROX_DISTINCT ARG_MAX ARG_MIN AVG BOOL_AND BOOL_OR CASE CAST
    CEIL COALESCE CONCAT CONCAT_WS COUNT COUNT_IF CURRENT_DATE DATE DATE_ADD
    DATE_DIFF DATE_SUB DATE_TRUNC DENSE_RANK EXTRACT FIRST FIRST_VALUE FLOOR
    GREATEST IF LAG LAST LAST_VALUE LEAD LEAST LENGTH LOGICAL_AND LOGICAL_OR
    LOWER MAX MEDIAN MIN MOD MONTH NULLIF OR RANK ROUND ROW_NUMBER STRFTIME
    SUBSTRING SUM TIME_TO_STR TIMESTAMP_TRUNC TRIM TRY_CAST UPPER YEAR
""".split())


def model_guidance():
    """Dialect and model shape used by this implementation of the warehouse port."""
    return ("Use one DuckDB SELECT per declared model, reading its immediate predecessor. "
            "Trusted returns distinct facts in declared input order. Refined implements the "
            "approved intent with the exact declared output schema. Cast aggregates "
            "when needed: SUM of BIGINT produces HUGEINT.")


def quote(name):
    return '"' + name.replace('"', '""') + '"'


def checked_select(text, output, expected):
    statements = sqlglot.parse(text, read="duckdb")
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
    return query.sql(dialect="duckdb", comments=False)


def load_queries(candidate, contract):
    validate(contract)
    read_artifacts(candidate, contract)
    specs = modules(contract)
    inputs = model_inputs(contract)
    root = Path(candidate).resolve()
    queries = {}
    for output, expected in inputs.items():
        path = (root / specs[output]).resolve()
        if root not in path.parents:
            raise ValueError(f"{output} module is outside the candidate")
        queries[output] = checked_select(path.read_text(encoding="utf-8"), output, expected)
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
                           "output_schema", expected=list(columns.items()), actual=actual, measure="Column schema")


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


def verify_output(con, table, output, grain_check=None):
    columns = output["columns"]
    schema(con, table, columns)
    nulls = " OR ".join(f"{quote(column)} IS NULL" for column in columns)
    if scalar(con, f"SELECT EXISTS(SELECT 1 FROM {table} WHERE {nulls})"):
        raise QualityError(f"Required output is null in {table}", "output_null", measure="Rows with required nulls",
                           expected=0, actual=count_rows(con, f"(SELECT 1 FROM {table} WHERE {nulls})"))
    duplicates = (con.execute(grain_check).fetchone() is not None if grain_check
                  else duplicate_key(con, table, output["key"]))
    if duplicates:
        keys = ", ".join(quote(column) for column in output["key"])
        bad_keys = count_rows(con, f"(SELECT 1 FROM {table} GROUP BY {keys} HAVING count(*) > 1)")
        raise QualityError(f"{table} has multiple rows for an output key", "output_grain",
                           measure="Duplicate output keys", expected=0, actual=bad_keys)
    return count_rows(con, table)


class DuckDBWarehouse:
    def __init__(self, db, candidate, contract):
        self.db = db
        self.candidate = candidate
        self.contract = contract

    def plan(self):
        queries = load_queries(self.candidate, self.contract)
        name = self.contract["id"]
        return ModelPlan(fingerprint(queries), queries[f"trusted_{name}"],
                         queries[f"refined_{name}"], queries[f"published_{name}"])

    @contextmanager
    def session(self):
        with connect(self.db) as con:
            yield DuckDBSession(con, self.contract, read_artifacts(self.candidate, self.contract))


class DuckDBSession:
    def __init__(self, con, contract, support):
        self.con = con
        spec = layout(contract)
        self.raw_ddl = support[spec["raw_ddl"]]
        self.publication_check = support[spec["publication_check"]]
        self.contract = contract
        self.name = contract["id"]
        self.landed, self.raw, self.trusted, self.refined, self.published = (
            quote(f"{layer}_{self.name}") for layer in ("landed", "raw", "trusted", "refined", "published")
        )

    def retain(self, run_id, source_name, payload):
        self.con.execute(f"CREATE TABLE IF NOT EXISTS {self.landed} "
                         "(delivery_id UUID PRIMARY KEY, source_name VARCHAR, payload BLOB)")
        self.con.execute(f"INSERT INTO {self.landed} VALUES (?, ?, ?)", [run_id, source_name, payload])

    def append_raw(self, rows):
        columns = self.contract["columns"]
        self.con.begin()
        self.con.execute(self.raw_ddl)
        schema(self.con, self.raw, columns)
        insert = f"INSERT INTO {self.raw} VALUES ({', '.join('?' for _ in columns)})"
        parsed = iter(rows)
        delivered = 0
        while True:
            batch = list(islice(parsed, 1024))
            if not batch:
                break
            self.con.executemany(insert, batch)
            delivered += len(batch)
        total = count_rows(self.con, self.raw)
        self.con.commit()
        return RawCounts(delivered, total)

    def begin_publication(self):
        self.con.begin()

    def build_trusted(self, model):
        expected = f"(SELECT DISTINCT * FROM {self.raw})"
        if duplicate_key(self.con, expected, self.contract["key"]):
            raise QualityError("Publication held because an immutable source key has conflicting facts",
                               "key_conflict")
        self.con.execute(f"CREATE OR REPLACE TABLE {self.trusted} AS " + model)
        schema(self.con, self.trusted, self.contract["columns"])
        expected_count = count_rows(self.con, expected)
        actual_count = count_rows(self.con, self.trusted)
        if different(self.con, self.trusted, expected):
            raise QualityError(f"Trusted facts differ from distinct source rows "
                               f"(expected {expected_count}, got {actual_count})", "trusted_identity",
                               expected_rows=expected_count, actual_rows=actual_count,
                               replayed_rows_across_deliveries=count_rows(self.con, self.raw)-expected_count)
        return TrustedCounts(expected_count, actual_count)

    def build_refined(self, model):
        self.con.execute(f"CREATE OR REPLACE TABLE {self.refined} AS " + model)
        return verify_output(self.con, self.refined, self.contract["output"])

    def stage_publication(self, model, run_id):
        self.con.execute(f"CREATE OR REPLACE TABLE {self.published} AS " + model)
        count = verify_output(self.con, self.published, self.contract["output"], self.publication_check)
        if different(self.con, self.published, self.refined):
            raise QualityError("Published facts differ from the refined output", "publication_identity",
                               actual_rows=count)
        self.con.execute("CREATE TABLE IF NOT EXISTS pipeline_publications "
                         "(run_id UUID PRIMARY KEY, published_at TIMESTAMPTZ, row_count BIGINT, "
                         "pipeline_id VARCHAR)")
        self.con.execute("INSERT INTO pipeline_publications VALUES (?, current_timestamp, ?, ?)",
                         [run_id, count, self.name])
        return count

    def commit_publication(self):
        self.con.commit()


def reconcile_publication(database, runs):
    """Reconcile journal claims with a single read-only snapshot of the target."""
    if not runs:
        return
    try:
        with duckdb.connect(str(database), read_only=True, config={"enable_external_access": "false"}) as reader:
            reader.begin()
            exists = scalar(reader, "SELECT count(*) FROM information_schema.tables "
                                    "WHERE table_schema='main' AND table_name='pipeline_publications'")
            markers = {}
            if exists:
                markers = dict(reader.execute(
                    "SELECT run_id::VARCHAR, pipeline_id FROM main.pipeline_publications "
                    "WHERE run_id IN (SELECT TRY_CAST(unnest(?) AS UUID))",
                    [[run["run"] for run in runs]],
                ).fetchall())
            layers = {}
            if scalar(reader, "SELECT count(*) FROM information_schema.tables "
                              "WHERE table_schema='watermark_state' AND table_name='stages'"):
                records = reader.execute(
                    "SELECT run_id::VARCHAR, product, stage, json_extract_string(result, '$.publication') "
                    "FROM watermark_state.stages WHERE run_id IN (SELECT TRY_CAST(unnest(?) AS UUID))",
                    [[run["run"] for run in runs]],
                ).fetchall()
                layers = {(run_id, product, stage): status for run_id, product, stage, status in records}
    except duckdb.Error:
        for run in runs:
            run.update(publication="unconfirmed", evidence="Publication marker unavailable")
        return

    for run in runs:
        run_id = run["run"]
        if run_id in markers and (run["pipeline"] is None or run["pipeline"] == markers[run_id]):
            run.update(publication="committed", evidence="DuckDB transaction marker")
        elif layers.get((run_id, run["pipeline"], "refined")) == "superseded":
            run.update(publication="superseded", evidence="A newer refined delivery was already visible")
        elif (run["last_event"] == "layer_committed" and
              layers.get((run_id, run["pipeline"], run["last_stage"])) == "pending"):
            run.update(publication="pending", evidence="DuckDB layer committed, awaiting refined publication")
        elif run["last_event"] == "failed" and run["publication"] == "not_committed":
            run["evidence"] = "Delivery failed without a committed publication marker"
        else:
            # The delivery could still be in progress at the time of this snapshot.
            run.update(publication="unconfirmed", evidence="No committed publication marker observed")
