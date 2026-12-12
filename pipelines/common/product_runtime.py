"""Execute one product layer against a durable snapshot of its delivery's predecessor.

Read run_stage for retries, then _execute for a fresh attempt. Capture commits
separately so a failed parse can be retried against exactly the same bytes.
The stage snapshot, public changes and stage receipt commit together.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any
from datetime import datetime, timezone
from io import BytesIO
from itertools import islice
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

import duckdb
import sqlglot

from adapters import CapturedInput, LocalDelivery, UpstreamInput
from adapters.publication import visible_report
from adapters.duckdb_analytics import (
    checked_select,
    connect,
    count_rows,
    different,
    quote,
    scalar,
    schema,
    verify_output,
)
from pipelines.common.errors import QualityError
from pipelines.common.records import report_digest
from harness.contracts import column_pii, fields, identifier
from harness.metadata import parse_yaml
from pipelines.common.product_layout import (
    effective_layer_sql,
    layer_checks,
    layer_schema,
    workspace_file,
)
from harness.telemetry import DeliveryTrace


PREDECESSOR = {"raw": "incoming", "trusted": "raw", "refined": "trusted"}


def run_stage(
    workspace: Path,
    contract: dict,
    database: str | Path,
    stage: str,
    delivery: str,
    release_id: str,
    source: str | Path | CapturedInput | UpstreamInput | None = None,
    before_commit: Callable[[], None] | None = None,
    *,
    airflow: dict[str, Any] | None = None,
    fixture: bool = False,
    coverage: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Execute or resume exactly one stage. A completed attempt returns its persisted receipt."""
    workspace = Path(workspace).resolve()
    database = Path(database).resolve()
    if stage not in PREDECESSOR or not delivery or not release_id:
        raise ValueError("Supply a product layer, delivery identifier and release ID")
    name = identifier(contract["id"])
    fields(contract["columns"], contract["key"], "input")
    fields(contract["output"]["columns"], contract["output"]["key"], "output")
    pinned = isinstance(source, UpstreamInput)
    if pinned and contract["source"]["kind"] != "pipeline":
        raise ValueError("A pinned upstream run applies only to a pipeline source")
    if stage == "raw" and contract["source"]["kind"] == "pipeline" and not (pinned or fixture):
        raise ValueError("Pipeline inputs require an explicit upstream run")
    if isinstance(source, (str, Path)):
        source = Path(source)
    # Retries share a run ID but each execution has its own trace.
    run = str(uuid5(NAMESPACE_URL, json.dumps(["watermark-product", name, delivery])))
    result: dict[str, Any] = dict(run=run, stage=stage, delivery=delivery, release_id=release_id, publication="pending")
    if coverage is not None:
        if stage != "raw":
            raise ValueError("Only raw can bind source coverage")
        result["coverage"] = coverage
    # DuckDB supports one writer process. This local lock also orders captures and visible
    # layer promotion across different products or simultaneous Airflow task processes.
    origin_path = source if isinstance(source, Path) else Path(name)
    if isinstance(source, UpstreamInput):
        origin_path = Path(f"upstream-{source.run}")
    elif isinstance(source, CapturedInput):
        origin_path = Path(source.name)
    trace = DeliveryTrace(
        database,
        origin_path,
        name,
        run_id=run,
        stage=stage,
        context=dict(execution_id=str(uuid4()), delivery=delivery, release_id=release_id, airflow=airflow),
    )
    try:
        with connect(database) as con:
            with trace.step(stage) as metrics:
                _initialize(con)
                public = quote(scalar(con, "SELECT current_database()")) + ".main."
                with trace.operation("Bind delivery to verified release"):
                    generation, origin = _bind(con, contract, public, run, delivery, release_id, stage, source)
                if origin is not None:
                    result["upstream"] = metrics["upstream"] = origin
                sql = "SELECT result FROM watermark_state.stages WHERE run_id=? AND stage=?"
                saved = con.execute(sql, [run, stage]).fetchone()
                if saved:
                    with trace.operation("Reuse committed stage receipt"):
                        result = json.loads(saved[0])
                else:
                    _execute(con, workspace, contract, public, generation, before_commit, result, trace)
                metrics.update(actual_rows=result["row_count"], replay=bool(saved), release_id=release_id)
                if stage == "raw":
                    metrics.update(delivery_rows=result["delivery_rows"], total_raw_rows=result["row_count"])
            event = "finished" if stage == "refined" else "layer_committed"
            trace.mark(event, publication=result["publication"])
    except Exception as exc:
        setattr(exc, "pipeline_run", run)
        trace.mark("failed", publication="not_committed", error_type=type(exc).__name__)
        raise
    return result


def _execute(con, workspace, contract, public, generation, before_commit, result, trace):
    """Commit one checked stage. Closing the connection on failure rolls back its transaction."""
    name = contract["id"]
    run, stage = result["run"], result["stage"]
    output = quote(stage + "_" + name)
    predecessor = PREDECESSOR[stage]
    input_table = quote(predecessor + "_" + name)
    snapshot = _snapshot(stage, run)
    with trace.operation("Validate layer SQL"):
        ddl, model, declared, checks = compile_stage_sql(workspace, contract, stage)
    schema_contract = contract["output"] if stage == "refined" else contract
    columns = schema_contract["columns"]

    required = [c for c, field in declared.items() if field["required"]]
    con.begin()
    with trace.operation("Prepare destination schema"):
        _prepare_destination(con, ddl, public + output, columns, required)
    if stage == "raw":
        with trace.operation("Decode captured input"):
            _load_incoming(con, run, input_table, contract, set(columns) - set(required))
            result["payload_sha256"] = con.execute(
                "SELECT sha256(payload) FROM watermark_state.deliveries WHERE run_id=?", [run]
            ).fetchone()[0]
    else:
        with trace.operation("Open committed predecessor snapshot"):
            prior = _open_predecessor(con, run, predecessor, input_table)
        if "coverage" in prior:
            result["coverage"] = prior["coverage"]

    # Check types before an insert could silently cast them to the destination schema.
    with trace.operation("Run transform and validate result schema"):
        con.execute("CREATE TEMP TABLE _stage_result AS " + model)
    _check_schema(con, declared, trace, result)
    _build_snapshot(con, contract, stage, input_table, snapshot, required, trace, result)
    _run_layer_checks(con, stage, output, snapshot, checks, trace, result)
    expected = result.get("coverage", {}).get("expected_report_sha256")
    if stage == "refined" and expected:
        actual = report_digest(con.execute(f"SELECT * FROM {snapshot}").fetchall())
        _compare(
            trace,
            result,
            "source_reconciliation",
            "source_reconciliation",
            expected,
            actual,
            measure="Complete report SHA-256",
        )
    result["row_count"] = count_rows(con, snapshot)

    with trace.operation("Commit checked layer"):
        _publish(con, public + output, snapshot, name, stage, generation, run, result)
        if before_commit:
            before_commit()
        result["committed_at"] = datetime.now(timezone.utc).isoformat()
        result["column_pii"] = {
            column: column_pii(annotation) for column, annotation in schema_contract.get("column_metadata", {}).items()
        }
        con.execute(
            "INSERT INTO watermark_state.stages VALUES (?, ?, ?, ?, ?)",
            [run, stage, name, generation, json.dumps(result)],
        )
        con.commit()


def _snapshot(stage: str, run: str) -> str:
    """Build a private relation name for a delivery's stage snapshot."""
    return "watermark_state." + quote(f"{stage}_{run}")


def _initialize(con: duckdb.DuckDBPyConnection) -> None:
    """Create the private warehouse schema and delivery bookkeeping tables."""
    con.execute("CREATE SCHEMA IF NOT EXISTS watermark_state")
    con.execute("""CREATE TABLE IF NOT EXISTS watermark_state.deliveries (
      run_id UUID PRIMARY KEY, product VARCHAR, delivery VARCHAR, release_id VARCHAR,
      generation BIGINT, source_name VARCHAR, payload BLOB, UNIQUE(product, generation))""")
    con.execute("""CREATE TABLE IF NOT EXISTS watermark_state.upstream_origins (
      run_id UUID PRIMARY KEY, origin VARCHAR NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS watermark_state.stages (
      run_id UUID, stage VARCHAR, product VARCHAR, generation BIGINT,
      result VARCHAR, PRIMARY KEY(run_id, stage))""")


def _capture_upstream(con, contract, selection):
    """Read only the explicitly chosen successful stage snapshot and preserve its origin."""
    source = contract["source"]
    product, layer = source["product"], source["layer"]
    run = str(UUID(selection.run))
    receipt = con.execute(
        """SELECT d.delivery, d.release_id, s.result
           FROM watermark_state.deliveries d JOIN watermark_state.stages s USING (run_id)
           WHERE d.run_id=? AND d.product=? AND s.product=? AND s.stage=?""",
        [run, product, product, layer],
    ).fetchone()
    stage_receipt = json.loads(receipt[2]) if receipt is not None else {}
    if not receipt or (layer == "refined" and stage_receipt["publication"] != "committed"):
        raise ValueError(f"Upstream snapshot is not committed for {product}.{layer}: {run}")
    pinned_pii = stage_receipt.get("column_pii", {})
    for column, annotation in contract.get("column_metadata", {}).items():
        if column_pii(annotation) == "non_pii" and pinned_pii.get(column) != "non_pii":
            raise ValueError(f"Input column {column} cannot downgrade pinned upstream PII classification")
    snapshot = _snapshot(layer, run)
    columns = contract["columns"]
    selected = ", ".join(map(quote, columns))
    query = f"SELECT {selected} FROM {snapshot}"
    desc = con.execute(f"DESCRIBE {query}").fetchall()
    if [(item[0], item[1]) for item in desc] != list(columns.items()):
        raise ValueError("Pinned upstream snapshot types differ from the downstream input contract")
    origin = dict(
        product=product,
        layer=layer,
        run=run,
        delivery=receipt[0],
        release_id=receipt[1],
    )
    payload = BytesIO()
    cursor = con.execute(query)
    i = 0
    while batch := cursor.fetchmany(1024):
        for row in batch:
            i += 1
            envelope = {"message_id": f"{run}:{i}", "data": dict(zip(columns, row))}
            payload.write(json.dumps(envelope, default=str).encode("utf-8") + b"\n")
    return f"{product}.{layer}.{run}", payload.getvalue(), origin


def _bind(con, contract, public, run, delivery, release_id, stage, source):
    """Freeze the input bytes and the pre-append raw baseline before parsing can fail."""
    sql = "SELECT release_id, generation FROM watermark_state.deliveries WHERE run_id=?"
    existing = con.execute(sql, [run]).fetchone()
    if existing:
        saved_release, generation = existing
        if saved_release != release_id:
            raise ValueError("Delivery already belongs to a different release")
        saved = con.execute("SELECT origin FROM watermark_state.upstream_origins WHERE run_id=?", [run]).fetchone()
        origin = json.loads(saved[0]) if saved else None
        if isinstance(source, UpstreamInput) and (origin is None or origin["run"] != str(UUID(source.run))):
            raise ValueError("Delivery already belongs to a different upstream run")
        return generation, origin
    if stage != "raw" or source is None:
        raise ValueError("The raw stage must capture this delivery first")
    origin = None
    if isinstance(source, UpstreamInput):
        source_name, payload, origin = _capture_upstream(con, contract, source)
    elif isinstance(source, CapturedInput):
        source_name, payload = source.name, source.payload
    else:
        reader = LocalDelivery(source, contract)
        source_name, payload = reader.name, reader.capture()
    name = contract["id"]
    generation = con.execute(
        "SELECT COALESCE(MAX(generation), 0) + 1 FROM watermark_state.deliveries WHERE product=?", [name]
    ).fetchone()[0]
    raw = "raw_" + name
    snapshot = _snapshot("raw", run)
    con.begin()
    con.execute(
        "INSERT INTO watermark_state.deliveries VALUES (?, ?, ?, ?, ?, ?, ?)",
        [run, name, delivery, release_id, generation, source_name, payload],
    )
    if origin is not None:
        con.execute(
            "INSERT INTO watermark_state.upstream_origins VALUES (?, ?)",
            [run, json.dumps(origin)],
        )
    if con.execute(
        "SELECT 1 FROM information_schema.tables WHERE table_catalog=current_database() "
        "AND table_schema='main' AND table_name=?",
        [raw],
    ).fetchone():
        schema(con, public + quote(raw), contract["columns"])
        con.execute(f"CREATE TABLE {snapshot} AS SELECT * FROM {public}{quote(raw)}")
    else:
        definitions = ", ".join(f"{quote(c)} {t}" for c, t in contract["columns"].items())
        con.execute(f"CREATE TABLE {snapshot} ({definitions})")
    con.commit()
    return generation, origin


def _load_incoming(con, run, incoming, contract, optional):
    """Decode frozen input bytes into a typed temporary DuckDB table."""
    source_name, payload = con.execute(
        "SELECT source_name, payload FROM watermark_state.deliveries WHERE run_id=?", [run]
    ).fetchone()
    columns = contract["columns"]
    definitions = ", ".join(f"{quote(c)} {t}" for c, t in columns.items())
    con.execute(f"CREATE TEMP TABLE {incoming} ({definitions})")
    rows = iter(LocalDelivery(Path(source_name), contract).rows(payload, optional))
    insert = f"INSERT INTO {incoming} VALUES ({', '.join('?' for _ in columns)})"
    while batch := list(islice(rows, 1024)):
        con.executemany(insert, batch)


def compile_stage_sql(workspace, contract, stage):
    """Load and validate the layer's DDL, transform and declared checks."""
    name = contract["id"]
    output = stage + "_" + name
    predecessor = PREDECESSOR[stage] + "_" + name
    schema_contract = contract["output"] if stage == "refined" else contract
    columns = schema_contract["columns"]
    folder = Path("pipelines") / stage / name

    def read(filename):
        """Read a declared stage artifact within the product workspace."""
        return workspace_file(workspace, folder / filename).read_text(encoding="utf-8")

    metadata_path = workspace_file(workspace, folder / "layer.yaml")
    metadata = parse_yaml(read("layer.yaml")) if metadata_path.exists() else {}
    declared = layer_schema(contract, stage, metadata)
    ddl_text, checks_text = read("ddl.sql"), read("checks.sql")
    if "schema" in metadata:
        ddl_text, checks_text = effective_layer_sql(contract, stage, metadata, ddl_text, checks_text)
    # The factory owns DDL. Compare its AST to the allowed declaration before executing it.
    declarations = ", ".join(
        f"{quote(c)} {kind}" + (" NOT NULL" if declared[c]["required"] else "") for c, kind in columns.items()
    )
    ddl = f"CREATE TABLE IF NOT EXISTS {quote(output)} ({declarations})"
    if sqlglot.parse(ddl_text, read="duckdb") != [sqlglot.parse_one(ddl, read="duckdb")]:
        raise ValueError(f"{output} DDL differs from the declared columns")
    model = checked_select(read("transform.sql"), output, predecessor)
    check = checked_select(checks_text, f"{output} checks", output)
    checks = [("layer_check", check)]
    for rule in layer_checks(metadata):
        label = rule["name"]
        try:
            query = checked_select(read(rule["sql"]), label, (output, predecessor))
        except (OSError, ValueError, sqlglot.errors.SqlglotError) as exc:
            raise QualityError(f"{label}: {exc}", label, check_name=label) from exc
        checks.append((label, query))
    return ddl, model, declared, checks


def _prepare_destination(con, ddl, destination, columns, required):
    """Allow a previously required field to become optional in an existing table."""
    con.execute(ddl)
    schema(con, destination, columns)
    if len(required) < len(columns):
        for column, _, nullable, *_ in con.execute(f"DESCRIBE {destination}").fetchall():
            if column not in required and nullable == "NO":
                con.execute(f"ALTER TABLE {destination} ALTER COLUMN {quote(column)} DROP NOT NULL")


def _open_predecessor(con, run, predecessor, input_table):
    """Shadow the public table so the model sees only this delivery's input."""
    row = con.execute(
        "SELECT result FROM watermark_state.stages WHERE run_id=? AND stage=?", [run, predecessor]
    ).fetchone()
    if not row:
        raise ValueError(f"Delivery requires a committed {predecessor} stage")
    con.execute(f"CREATE TEMP VIEW {input_table} AS SELECT * FROM {_snapshot(predecessor, run)}")
    return json.loads(row[0])


def _build_snapshot(con, contract, stage, input_table, snapshot, required, trace, result):
    """Raw extends its captured history. Downstream transforms replace the entire snapshot."""
    if stage == "raw":
        with trace.operation("Verify source identity and snapshot rows"):
            result["delivery_rows"] = count_rows(con, "_stage_result")
            if different(con, "_stage_result", input_table):
                raise QualityError(
                    "Raw rows differ from the complete typed delivery",
                    "raw_identity",
                    expected="All captured rows including duplicates",
                    actual="Different row multiset",
                    expected_rows=count_rows(con, input_table),
                    actual_rows=result["delivery_rows"],
                )
            con.execute(f"INSERT INTO {snapshot} SELECT * FROM _stage_result")
        # Check required fields across history as well as the new batch.
        _check_required(con, snapshot, required, trace, result)
        return

    _check_required(con, "_stage_result", required, trace, result)
    operation = "Validate output grain and snapshot rows"
    if stage == "trusted":
        operation = (
            "Check revisions and snapshot current facts"
            if contract.get("corrections")
            else "Check immutable keys and snapshot facts"
        )
    with trace.operation(operation):
        if stage == "trusted":
            _verify_trusted(con, input_table, contract)
        else:
            verify_output(con, "_stage_result", contract["output"], required)
        con.execute(f"CREATE TABLE {snapshot} AS SELECT * FROM _stage_result")


def _run_layer_checks(con, stage, output, snapshot, checks, trace, result):
    """Each query returns violations. Even stale attempts check their own snapshot."""
    con.execute(f"CREATE TEMP VIEW {output} AS SELECT * FROM {snapshot}")
    for label, query in checks:
        with trace.operation(f"Run quality check {label}") as facts:
            facts.update(check_name=label, rule=label, expected=0, measure="Failing rows")
            try:
                failures = count_rows(con, f"({query})")
            except duckdb.Error as exc:
                raise QualityError(f"{label} could not run: {exc}", label, check_name=label) from exc
            facts["actual"] = failures
            if failures:
                raise QualityError(
                    f"{stage} checks returned failing rows ({label})",
                    label,
                    measure="Failing rows",
                    expected=0,
                    actual=failures,
                    check_name=label,
                )
            result["checks"].append(label)


def _publish(con, destination, snapshot, name, stage, generation, run, result):
    """Append every raw batch once. Only the newest completed downstream generation wins."""
    if stage == "raw":
        # The snapshot includes history. Appending it would duplicate earlier batches.
        con.execute(f"INSERT INTO {destination} SELECT * FROM _stage_result")
        return

    newer = con.execute(
        "SELECT 1 FROM watermark_state.stages WHERE product=? AND stage=? AND generation>? LIMIT 1",
        [name, stage, generation],
    ).fetchone()
    if newer:
        if stage == "refined":
            result["publication"] = "superseded"
        return

    con.execute(f"DELETE FROM {destination}")
    con.execute(f"INSERT INTO {destination} SELECT * FROM {snapshot}")
    if stage == "refined":
        result["publication"] = "committed"
        con.execute("""CREATE TABLE IF NOT EXISTS pipeline_publications (
            run_id UUID PRIMARY KEY, published_at TIMESTAMPTZ, row_count BIGINT, pipeline_id VARCHAR)""")
        con.execute(
            "INSERT INTO pipeline_publications VALUES (?, current_timestamp, ?, ?)",
            [run, result["row_count"], name],
        )


def _compare(trace, result, label, rule, expected, observed, **context):
    """Record a measured check and reject unexpected results."""
    with trace.operation(f"Run quality check {label}") as facts:
        facts.update(check_name=label, expected=expected, actual=observed, **context)
        if observed != expected:
            raise QualityError(f"{label} failed: expected {expected}, observed {observed}", rule, **facts)
        result["checks"].append(label)


def _check_schema(con, declared, trace, result):
    """Check staged column order and types against the declared schema."""
    result["checks"] = []
    actual = {name: kind for name, kind, *_ in con.execute("DESCRIBE _stage_result").fetchall()}

    _compare(trace, result, "schema_columns", "output_schema", list(declared), list(actual), measure="Ordered columns")
    for column, definition in declared.items():
        label = f"schema_type_{column}"
        _compare(
            trace,
            result,
            label,
            "output_schema",
            definition["type"],
            actual[column],
            field=column,
            measure="Column type",
        )


def _check_required(con, table, required, trace, result):
    """Measure null violations for columns declared required."""
    if not required:
        return
    expressions = ", ".join(f"count(*) FILTER (WHERE {quote(c)} IS NULL)" for c in required)
    null_counts = con.execute(f"SELECT {expressions} FROM {table}").fetchone()
    for column, count in zip(required, null_counts):
        label = f"schema_required_{column}"
        _compare(trace, result, label, "output_null", 0, count, field=column, measure="Rows with required nulls")


def _verify_trusted(con, input_table, contract):
    """Check trusted rows against key conflicts and correction ordering."""
    facts = f"(SELECT DISTINCT * FROM {input_table})"
    keys = [quote(column) for column in contract["key"]]
    policy = contract.get("corrections")
    ordering = [quote(policy[role]) for role in ("revision", "updated_at")] if policy else []
    grain = ", ".join(keys + ordering)
    conflicts = count_rows(con, f"(SELECT 1 FROM {facts} GROUP BY {grain} HAVING count(*) > 1)")
    if conflicts:
        message = (
            "Conflicting facts at the same revision and update time"
            if policy
            else "Immutable source key has conflicting facts"
        )
        raise QualityError(
            message, "key_conflict", check_name="key_conflict", measure="Conflicting keys", expected=0, actual=conflicts
        )
    expected, label = facts, "distinct raw facts"
    if policy:
        order = ", ".join(column + " DESC" for column in ordering)
        expected = (
            f"(SELECT * FROM {facts} QUALIFY row_number() OVER (PARTITION BY {', '.join(keys)} ORDER BY {order}) = 1)"
        )
        label = "current raw facts by revision and update time"
    if different(con, "_stage_result", expected):
        raise QualityError(
            f"Trusted rows differ from {label}",
            "trusted_identity",
            expected=label.capitalize(),
            actual="Different row multiset",
            expected_rows=count_rows(con, expected),
            actual_rows=count_rows(con, "_stage_result"),
        )


def read_publication(database, name, receipt):
    """Observe this exact version after commit through a fresh read-only connection."""
    with connect(database, read_only=True) as reader:
        reader.begin()
        visible = visible_report(reader, name)
        if visible is None:
            raise ValueError("Expected a committed report")
        if visible["run"] != receipt["run"]:
            # A newer publication won the race. It cannot prove this interval by itself.
            return None
        table = "main." + quote("refined_" + name)
        if visible != receipt or different(reader, table, _snapshot("refined", receipt["run"])):
            raise ValueError("Public report differs from its checked snapshot")
        return datetime.now(timezone.utc)
