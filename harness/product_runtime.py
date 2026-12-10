"""Execute one product layer against a durable snapshot of its delivery's predecessor."""
import fcntl
import json
from itertools import islice
from pathlib import Path
from uuid import NAMESPACE_URL, uuid4, uuid5

import sqlglot

from adapters import LocalDelivery
from adapters.duckdb_analytics import (
    checked_select, connect, count_rows, different, duplicate_key, quote, scalar, schema,
    verify_output,
)
from factory_core.execution import QualityError
from harness.contracts import fields, identifier
from harness.product_layout import workspace_file
from harness.telemetry import DeliveryTrace


PREDECESSOR = {"raw": "incoming", "trusted": "raw", "refined": "trusted"}


def _snapshot(stage, run):
    return "watermark_state." + quote(f"{stage}_{run}")


def _initialize(con):
    con.execute("CREATE SCHEMA IF NOT EXISTS watermark_state")
    con.execute("""CREATE TABLE IF NOT EXISTS watermark_state.deliveries (
      run_id UUID PRIMARY KEY, product VARCHAR, delivery VARCHAR, release_id VARCHAR,
      generation BIGINT, source_name VARCHAR, payload BLOB, UNIQUE(product, generation))""")
    con.execute("""CREATE TABLE IF NOT EXISTS watermark_state.stages (
      run_id UUID, stage VARCHAR, product VARCHAR, generation BIGINT,
      result VARCHAR, PRIMARY KEY(run_id, stage))""")


def _stage_sql(workspace, contract, stage):
    name = contract["id"]
    output = stage + "_" + name
    predecessor = PREDECESSOR[stage] + "_" + name
    columns = contract["output"]["columns"] if stage == "refined" else contract["columns"]
    folder = Path("pipelines") / stage / name

    def read(filename):
        return workspace_file(workspace, folder / filename).read_text(encoding="utf-8")

    # The factory owns DDL. Compare its AST to the allowed declaration before executing it.
    declarations = ", ".join(f"{quote(c)} {kind} NOT NULL" for c, kind in columns.items())
    ddl = f"CREATE TABLE IF NOT EXISTS {quote(output)} ({declarations})"
    if sqlglot.parse(read("ddl.sql"), read="duckdb") != [sqlglot.parse_one(ddl, read="duckdb")]:
        raise ValueError(f"{output} DDL differs from the declared columns")
    model = checked_select(read("transform.sql"), output, predecessor)
    check = checked_select(read("checks.sql"), f"{output} checks", output)
    return ddl, model, check


def _bind(con, contract, public, run, delivery, release_id, stage, source):
    """Freeze the input bytes and the pre-append raw baseline before parsing can fail."""
    existing = con.execute("""SELECT release_id, generation FROM watermark_state.deliveries
                              WHERE run_id=?""", [run]).fetchone()
    if existing:
        if existing[0] != release_id:
            raise ValueError("Delivery already belongs to a different release")
        return existing[1]
    if stage != "raw" or source is None:
        raise ValueError("The raw stage must capture this delivery first")
    reader = LocalDelivery(source, contract)
    payload = reader.capture()
    name = contract["id"]
    generation = con.execute("SELECT COALESCE(MAX(generation), 0) + 1 FROM watermark_state.deliveries "
                             "WHERE product=?", [name]).fetchone()[0]
    raw = "raw_" + name
    snapshot = _snapshot("raw", run)
    con.begin()
    con.execute("INSERT INTO watermark_state.deliveries VALUES (?, ?, ?, ?, ?, ?, ?)",
                [run, name, delivery, release_id, generation, reader.name, payload])
    if con.execute("SELECT 1 FROM information_schema.tables WHERE table_catalog=current_database() "
                   "AND table_schema='main' AND table_name=?", [raw]).fetchone():
        schema(con, public + quote(raw), contract["columns"])
        con.execute(f"CREATE TABLE {snapshot} AS SELECT * FROM {public}{quote(raw)}")
    else:
        definitions = ", ".join(f"{quote(c)} {t}" for c, t in contract["columns"].items())
        con.execute(f"CREATE TABLE {snapshot} ({definitions})")
    con.commit()
    return generation


def _load_incoming(con, run, incoming, contract):
    source_name, payload = con.execute("SELECT source_name, payload FROM watermark_state.deliveries "
                                       "WHERE run_id=?", [run]).fetchone()
    columns = contract["columns"]
    definitions = ", ".join(f"{quote(c)} {t}" for c, t in columns.items())
    con.execute(f"CREATE TEMP TABLE {incoming} ({definitions})")
    rows = iter(LocalDelivery(Path(source_name), contract).rows(payload))
    insert = f"INSERT INTO {incoming} VALUES ({', '.join('?' for _ in columns)})"
    while batch := list(islice(rows, 1024)):
        con.executemany(insert, batch)


def _execute(con, workspace, contract, public, run, stage, generation, before_commit, result):
    name = contract["id"]
    output = quote(stage + "_" + name)
    predecessor = PREDECESSOR[stage]
    input_table = quote(predecessor + "_" + name)
    snapshot = _snapshot(stage, run)
    ddl, model, check = _stage_sql(workspace, contract, stage)
    columns = contract["output"]["columns"] if stage == "refined" else contract["columns"]

    con.begin()
    con.execute(ddl)
    schema(con, public + output, columns)
    if stage == "raw":
        _load_incoming(con, run, input_table, contract)
    else:
        if not con.execute("SELECT 1 FROM watermark_state.stages WHERE run_id=? AND stage=?",
                           [run, predecessor]).fetchone():
            raise ValueError(f"Delivery requires a committed {predecessor} stage")
        con.execute(f"CREATE TEMP VIEW {input_table} AS SELECT * FROM {_snapshot(predecessor, run)}")

    # Validate the result before any cast into the declared destination column types.
    con.execute("CREATE TEMP TABLE _stage_result AS " + model)
    schema(con, "_stage_result", columns)
    if stage == "raw":
        if different(con, "_stage_result", input_table):
            raise QualityError("Raw rows differ from the complete typed delivery", "raw_identity",
                               expected="All captured rows including duplicates", actual="Different row multiset",
                               expected_rows=count_rows(con, input_table), actual_rows=count_rows(con, "_stage_result"))
        result["delivery_rows"] = count_rows(con, "_stage_result")
        con.execute(f"INSERT INTO {snapshot} SELECT * FROM _stage_result")
    else:
        if stage == "trusted":
            expected = f"(SELECT DISTINCT * FROM {input_table})"
            if duplicate_key(con, expected, contract["key"]):
                keys = ", ".join(quote(column) for column in contract["key"])
                conflicts = count_rows(con, f"(SELECT 1 FROM {expected} GROUP BY {keys} HAVING count(*) > 1)")
                raise QualityError("Immutable source key has conflicting facts", "key_conflict",
                                   measure="Conflicting keys", expected=0, actual=conflicts)
            if different(con, "_stage_result", expected):
                raise QualityError("Trusted rows differ from distinct raw facts", "trusted_identity",
                                   expected="Distinct raw facts", actual="Different row multiset",
                                   expected_rows=count_rows(con, expected), actual_rows=count_rows(con, "_stage_result"))
        else:
            verify_output(con, "_stage_result", contract["output"])
        con.execute(f"CREATE TABLE {snapshot} AS SELECT * FROM _stage_result")

    # Checks always see this delivery's proposed output, including on a stale attempt.
    con.execute(f"CREATE TEMP VIEW {output} AS SELECT * FROM {snapshot}")
    failures = count_rows(con, f"({check})")
    if failures:
        raise QualityError(f"{stage} checks returned failing rows", "layer_check",
                           measure="Failing rows", expected=0, actual=failures)
    result["row_count"] = count_rows(con, snapshot)
    if stage == "raw":
        # Late completion appends only this delivery's rows. Its frozen snapshot excludes
        # newer deliveries, while future captures see every successfully appended batch.
        con.execute(f"INSERT INTO {public}{output} SELECT * FROM _stage_result")
    else:
        newer = con.execute("SELECT 1 FROM watermark_state.stages WHERE product=? AND stage=? "
                            "AND generation>? LIMIT 1", [name, stage, generation]).fetchone()
        if not newer:
            con.execute(f"DELETE FROM {public}{output}")
            con.execute(f"INSERT INTO {public}{output} SELECT * FROM {snapshot}")
        if stage == "refined":
            result["publication"] = "superseded" if newer else "committed"
            if not newer:
                con.execute("""CREATE TABLE IF NOT EXISTS pipeline_publications (
                    run_id UUID PRIMARY KEY, published_at TIMESTAMPTZ, row_count BIGINT, pipeline_id VARCHAR)""")
                con.execute("INSERT INTO pipeline_publications VALUES (?, current_timestamp, ?, ?)",
                            [run, result["row_count"], name])
    con.execute("INSERT INTO watermark_state.stages VALUES (?, ?, ?, ?, ?)",
                [run, stage, name, generation, json.dumps(result)])
    if before_commit:
        before_commit()
    con.commit()
    return result


def run_stage(workspace: Path, contract: dict, database: Path, stage: str,
              delivery: str, release_id: str, source=None, before_commit=None, *, airflow=None):
    """Execute or resume exactly one stage. A completed attempt returns its persisted receipt."""
    workspace = Path(workspace).resolve()
    database = Path(database).resolve()
    if stage not in PREDECESSOR or not delivery or not release_id:
        raise ValueError("Supply a product layer, delivery identifier and release ID")
    name = identifier(contract["id"])
    fields(contract["columns"], contract["key"], "input")
    fields(contract["output"]["columns"], contract["output"]["key"], "output")
    source = Path(source) if source is not None else None
    run = str(uuid5(NAMESPACE_URL, json.dumps(["watermark-product", name, delivery])))
    result = dict(run=run, stage=stage, delivery=delivery, release_id=release_id, publication="pending")
    # DuckDB supports one writer process. This local lock also orders captures and visible
    # layer promotion across different products or simultaneous Airflow task processes.
    trace = DeliveryTrace(database, source or Path(name), name, run_id=run, stage=stage,
                          context=dict(execution_id=str(uuid4()), delivery=delivery, release_id=release_id,
                                       airflow=airflow))
    try:
        with open(str(database) + ".product.lock", "a+b") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with trace.step(stage) as metrics, connect(database) as con:
                _initialize(con)
                public = quote(scalar(con, "SELECT current_database()")) + ".main."
                generation = _bind(con, contract, public, run, delivery, release_id, stage, source)
                saved = con.execute("SELECT result FROM watermark_state.stages WHERE run_id=? AND stage=?",
                                    [run, stage]).fetchone()
                if saved:
                    result = json.loads(saved[0])
                else:
                    result = _execute(con, workspace, contract, public, run, stage, generation, before_commit, result)
                metrics.update(actual_rows=result["row_count"], replay=bool(saved), release_id=release_id)
                if stage == "raw":
                    metrics.update(delivery_rows=result["delivery_rows"], total_raw_rows=result["row_count"])
            trace.mark("finished" if stage == "refined" else "layer_committed", publication=result["publication"])
    except Exception as exc:
        exc.pipeline_run = run
        trace.mark("failed", publication="not_committed", error_type=type(exc).__name__)
        raise
    return result
