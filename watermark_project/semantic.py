"""Compile a local additive metric and bind it to a confirmed Watermark report."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from adapters.ontop import ontop
from typing import Any
from datetime import datetime, timezone
from watermark_project import registry

import duckdb
from pyshacl import validate
from rdflib import Graph, Literal, Namespace, RDF

from adapters.duckdb_analytics import connect, quote
from adapters.publication import visible_report
from harness.contracts import identifier, mapping, pipeline_tags
from harness.metadata import parse_yaml
from pipelines.common import release
from pipelines.common.product_layout import workspace_file
from watermark_project import operations, project

BASE = "https://watermark.example/"
WM = Namespace(BASE)
SHAPES = """@prefix wm: <https://watermark.example/> .
@prefix sh: <http://www.w3.org/ns/shacl#> .
wm:MetricShape a sh:NodeShape ; sh:targetClass wm:Metric ;
 sh:property [ sh:path wm:owner ; sh:minCount 1 ; sh:maxCount 1 ] ;
 sh:property [ sh:path wm:dimension ; sh:minCount 1 ] ;
 sh:property [ sh:path wm:source ; sh:minCount 1 ; sh:maxCount 1 ] .
"""
TEMPLATE = """version: 1
source: SOURCE
owner: retail-operations
metric: returned_units
column: total_units
aggregation: sum
unit: units
dimensions: [store, product]
time: current_snapshot
examples:
  rows: [[Downtown, kettle, 12], [Downtown, toaster, 8], [Uptown, kettle, 15], [Uptown, toaster, 5]]
  cases:
    - expected: [[40]]
    - group_by: store
      expected: [[Downtown, 20], [Uptown, 20]]
    - filter: product=kettle
      expected: [[27]]
    - group_by: customer
      reject: unsupported_dimension
    - group_by: snapshot_time
      reject: non_additive_snapshot
"""


def digest(value: Any) -> str:
    """Hash canonical JSON so equivalent key order gives the same binding."""
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def check(spec: dict, contract: dict) -> None:
    """Require the complete output key and a reviewed integer measure."""
    mapping(spec, TEMPLATE_FIELDS, "semantic product", ("concepts",))
    dims = spec["dimensions"]
    concepts = spec.get("concepts", {})
    if not isinstance(concepts, dict) or not isinstance(dims, list) or any(d not in dims for d in concepts):
        raise ValueError("Map only declared dimensions to shared concepts")
    for concept in concepts.values():
        identifier(concept)
    col = identifier(spec["column"])
    identifier(spec["metric"])
    out = contract["output"]
    if contract["id"] != spec["source"] or pipeline_tags(contract)["contains_pii"] is not False:
        raise ValueError("Expected a matching non-PII source")
    if (
        not isinstance(spec["owner"], str)
        or not spec["owner"].strip()
        or not isinstance(spec["unit"], str)
        or not spec["unit"].strip()
    ):
        raise ValueError("Supply owner and unit")
    if spec["version"] != 1 or spec["aggregation"] != "sum" or spec["time"] != "current_snapshot":
        raise ValueError("Only current_snapshot sum version 1 is supported")
    if (
        not dims
        or dims != out["key"]
        or "snapshot_time" in dims
        or any(out["columns"][identifier(d)] != "VARCHAR" for d in dims)
    ):
        raise ValueError("Dimensions must match the string output key")
    if out["columns"].get(col) != "BIGINT" or set(out["columns"]) != set(dims + [col]):
        raise ValueError("Expected dimensions and one BIGINT measure")


TEMPLATE_FIELDS = (
    "version",
    "source",
    "owner",
    "metric",
    "column",
    "aggregation",
    "unit",
    "dimensions",
    "time",
    "examples",
)


def query(db: duckdb.DuckDBPyConnection, spec: dict, table: str, group: str, condition: str) -> dict:
    """Allow only declared columns and bind all user values as parameters."""
    if not isinstance(group, str) or not isinstance(condition, str):
        raise ValueError("Expected string group and filter")
    groups = group.split(",") if group else []
    field, sep, value = condition.partition("=")
    if condition and not sep:
        raise ValueError("Expected dimension=value")
    for dim in groups + ([field] if condition else []):
        if dim == "snapshot_time":
            raise ValueError("non_additive_snapshot")
        if dim not in spec["dimensions"]:
            raise ValueError("unsupported_dimension")
    if len(set(groups)) != len(groups):
        raise ValueError("Duplicate dimension")
    keys = ", ".join(map(quote, groups))
    sql = f"SELECT {keys + ', ' if keys else ''}SUM({quote(spec['column'])}) AS metric_value FROM {table}"
    params = []
    if condition:
        sql += f" WHERE {quote(field)} = ?"
        params.append(value)
    if keys:
        sql += f" GROUP BY {keys} ORDER BY {keys}"
    rows = [list(row) for row in db.execute(sql, params).fetchall()]
    return dict(columns=groups + [spec["metric"]], rows=rows, sql=sql, parameters=params)


def verify(spec: dict) -> int:
    """Execute authored expected results and named refusals on disposable data."""
    examples = spec["examples"]
    mapping(examples, ("rows", "cases"), "examples")
    fields = spec["dimensions"]
    if not examples["rows"] or not examples["cases"]:
        raise ValueError("Supply test rows and cases")
    if (
        not isinstance(examples["cases"], list)
        or not isinstance(examples["rows"], list)
        or any(not isinstance(r, list) or len(r) != len(fields) + 1 for r in examples["rows"])
    ):
        raise ValueError("Expected lists of cases and complete fixture rows")
    passed = 0
    with duckdb.connect() as db:
        ddl = ", ".join(quote(d) + " VARCHAR NOT NULL" for d in fields)
        db.execute(f"CREATE TABLE fixture ({ddl}, {quote(spec['column'])} BIGINT NOT NULL)")
        db.executemany("INSERT INTO fixture VALUES (" + ",".join(["?"] * (len(fields) + 1)) + ")", examples["rows"])
        for case in examples["cases"]:
            mapping(case, (), "case", ("group_by", "filter", "expected", "reject"))
            if ("expected" in case) == ("reject" in case):
                raise ValueError("Choose expected or reject")
            try:
                result = query(db, spec, "fixture", case.get("group_by", ""), case.get("filter", ""))
            except ValueError as exc:
                if str(exc) != case.get("reject"):
                    raise
            else:
                if result["rows"] != case.get("expected"):
                    raise ValueError(f"Unexpected semantic result: {result['rows']}")
                passed += 1
    if not passed:
        raise ValueError("Require a positive result case")
    return len(examples["cases"])


def artifacts(name: str, spec: dict) -> dict[str, str]:
    """Generate validated metadata and one logical mapping over the public interface."""
    g = Graph()
    g.bind("wm", WM)
    metric = WM[name + "/" + spec["metric"]]
    g.add((metric, RDF.type, WM.Metric))
    g.add((metric, WM.source, WM["product/" + spec["source"]]))
    for key in ("owner", "unit", "column", "aggregation", "time"):
        g.add((metric, WM[key], Literal(spec[key])))
    for d in spec["dimensions"]:
        g.add((metric, WM.dimension, Literal(d)))
    if not validate(g, shacl_graph=Graph().parse(data=SHAPES, format="turtle"))[0]:
        raise ValueError("Metric failed SHACL")
    path = "/".join("{" + d + "}" for d in spec["dimensions"])
    pairs = " ;\n".join(
        f'rr:predicateObjectMap [ rr:predicate <{BASE}{name}/{d}> ; rr:objectMap [ rr:column "{d}" ] ]'
        for d in spec["dimensions"] + [spec["column"]]
    )
    ttl = f"""@prefix rr: <http://www.w3.org/ns/r2rml#> .
<{BASE}map/{name}> a rr:TriplesMap ;
rr:logicalTable [ rr:tableName "refined_{spec["source"]}" ] ;
rr:subjectMap [ rr:template "{BASE}row/{name}/{path}" ; rr:class <{BASE}Summary> ] ;
{pairs} .
"""
    Graph().parse(data=ttl, format="turtle")
    return {"metadata.ttl": g.serialize(), "mapping.ttl": ttl, "shapes.ttl": SHAPES}


def confirmed(data: Path, binding: dict) -> dict:
    """Validate the exact release and age policy before serving a metric."""
    spec = binding["spec"]
    key, manifest = operations.active(data, spec["source"])
    if key != binding["release_id"]:
        raise ValueError("Physical release changed. Redeploy semantic product")
    check(spec, release.validate_manifest(manifest))
    report = operations.confirm(data, spec["source"], key)
    age = (datetime.now(timezone.utc) - datetime.fromisoformat(report["committed_at"])).total_seconds()
    if binding.get("max_age") and age > binding["max_age"]:
        raise ValueError("Expired semantic publication")
    return report


def prepare(data: Path, name: str, spec: dict, key: str, follow: bool, max_age: int) -> dict:
    """Recompile and test the frozen contract against the confirmed physical release."""
    if max_age < 0:
        raise ValueError("Expected nonnegative maximum age in seconds")
    binding = dict(spec=spec, release_id=key, follow=follow, max_age=max_age)
    report = confirmed(data, binding)
    _, manifest = operations.active(data, spec["source"])
    contract = release.validate_manifest(manifest)
    binding.update(
        run=report["run"],
        committed_at=report["committed_at"],
        checks=verify(spec),
        artifacts=artifacts(name, spec),
        physical_owner=pipeline_tags(contract)["owner"] or "unassigned",
        rows=report["row_count"],
        physical_checks=report["checks"],
        transforms={
            stage: manifest["files"][f"pipelines/{stage}/{spec['source']}/transform.sql"]
            for stage in ("trusted", "refined")
        },
    )
    return binding


def refresh(root: Path, data: Path, source: str = "") -> dict:
    """Rebind opt-in products from accepted definitions, never from author drafts."""
    state = registry.load(root)
    changes = {}
    for name, binding in state["products"].items():
        spec = binding["spec"]
        if not binding["follow"] or (source and spec["source"] != source):
            continue
        key = operations.compatible_release(data, spec["source"], binding["release_id"])
        report = confirmed(data, dict(binding, release_id=key))
        if report["run"] != binding["run"] or key != binding["release_id"]:
            changes[name] = prepare(data, name, spec, key, True, binding["max_age"])
    if changes:
        state = registry.publish(root, state, changes, "refresh")
    return dict(revision=state["revision"], updated=list(changes))


def catalog(root: Path, data: Path) -> dict:
    """Expose live status alongside the last accepted graph, including held metrics."""
    state = registry.load(root)
    for name, entry in state["products"].items():
        entry["history"] = registry.history(state, name)
        try:
            report = confirmed(data, entry)
            entry["status"] = "confirmed" if entry["run"] == report["run"] else "snapshot changed"
        except (ValueError, OSError, duckdb.Error) as exc:
            entry["status"] = str(exc)
    state.pop("events")
    return state


def execute(root: Path, data: Path, args: argparse.Namespace, limit: int) -> dict:
    """Keep drafts independent of active definitions and reject changed publications."""
    if args.action == "catalog":
        return catalog(root, data)
    if args.action == "refresh":
        return refresh(root, data)
    name = identifier(args.name)
    state = registry.load(root)
    if args.action == "impact":
        if args.concept:
            concept = f"<{BASE}dimension/{name}>"
            metrics = sorted({s for s, p, o, _ in state["triples"] if o == concept and p == "wm:groupsBy"})
            return dict(
                revision=state["revision"],
                upstream=concept,
                downstream=metrics,
                affected=sorted(n for n in state["products"] if any(m.startswith(f"<{BASE}{n}/") for m in metrics)),
            )
        upstream = f"<{BASE}raw/{name}>"
        downstream = sorted({o for s, p, o, _ in state["triples"] if s == upstream and p == "wm:impacts"})
        return dict(
            revision=state["revision"],
            upstream=upstream,
            downstream=downstream,
            affected=sorted(n for n in state["products"] if f"<{BASE}semantic/{n}>" in downstream),
        )
    if args.action == "history":
        return dict(events=registry.history(state, name))
    if args.action == "rollback":
        previous = next((e["changes"].get(name) for e in state["events"] if e["revision"] == args.revision), None)
        if not previous:
            raise ValueError("Unknown revision for this product")
        key = operations.compatible_release(data, previous["spec"]["source"], previous["release_id"])
        binding = prepare(data, name, previous["spec"], key, previous["follow"], previous["max_age"])
        updated = registry.publish(root, state, {name: binding}, "rollback")
        return dict(revision=updated["revision"], run=binding["run"])
    path = workspace_file(root, f"semantic/{name}/product.yaml")
    active = workspace_file(root, f".watermark/semantic/{name}/active.json")
    action = args.action
    if action == "create":
        source = identifier(args.source)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x") as file:
            file.write(TEMPLATE.replace("SOURCE", source))
        return {"draft": str(path)}
    draft = action in ("build", "verify", "deploy", "preview")
    if draft:
        spec = parse_yaml(sys.stdin.read() if action == "preview" else path.read_text())
        mapping(spec, TEMPLATE_FIELDS, "semantic product", ("concepts",))
        source = identifier(spec["source"])
        plan = project.compile_plan(root, source)
        check(spec, plan.contract)
        files = artifacts(name, spec)
        checks = verify(spec)
        previous = state["products"].get(name)
        breaking = [
            f
            for f in ("metric", "unit", "dimensions", "column", "aggregation", "time", "source", "concepts")
            if previous and previous["spec"].get(f) != spec.get(f)
        ]
        if action == "preview":
            return dict(checks=checks, revision=digest(spec), breaking=breaking, artifacts=files)
        if action != "deploy":
            for file, content in files.items():
                target = workspace_file(root, f".watermark/semantic/{name}/build/{file}")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content)
            return dict(checks=checks, revision=digest(spec), artifacts=list(files))
        if breaking and not args.accept_breaking:
            raise ValueError(f"Breaking change to {breaking}. Review before --accept-breaking")
        key = release.digest(operations.candidate(plan, limit)[0])
        binding = prepare(data, name, spec, key, args.follow, args.max_age)
        state = registry.publish(root, state, {name: binding}, "deploy")
        report = binding
    else:
        if name in state["products"]:
            binding = state["products"][name]
        else:
            record = json.loads(active.read_text())
            binding = record["binding"]
            if digest(binding) != record["revision"]:
                raise ValueError("Semantic binding integrity failure")
        spec = binding["spec"]
        source = identifier(spec["source"])
        key = binding["release_id"]
        report = confirmed(data, binding)
        if report["run"] != binding["run"]:
            raise ValueError("Published snapshot changed. Redeploy semantic product")
    evidence = dict(
        product=name,
        graph_revision=state["revision"],
        revision=digest(binding),
        release_id=key,
        run=report["run"],
        committed_at=report["committed_at"],
    )
    database = release.product_paths(data)[1]
    if action == "query":
        if args.metric != spec["metric"]:
            raise ValueError("Unknown metric")
        with connect(database, read_only=True) as db:
            db.begin()
            if visible_report(db, source) != report:
                raise ValueError("Publication changed")
            result = query(db, spec, "main." + quote("refined_" + source), args.group_by, args.filter)
        return dict(evidence, **result)
    if action == "discover":
        graph = Graph().parse(data=artifacts(name, spec)["metadata.ttl"], format="turtle")
        rows = graph.query(
            "PREFIX wm: <https://watermark.example/> SELECT ?m ?owner ?dimension WHERE { ?m a wm:Metric ; wm:owner ?owner ; wm:dimension ?dimension } ORDER BY ?dimension"
        )
        return dict(evidence, metrics=[list(map(str, row)) for row in rows if isinstance(row, tuple)])
    if action == "ontop":
        csv = ontop(database, name, spec, artifacts(name, spec)["mapping.ttl"])
        if operations.confirm(data, source, key) != report:
            raise ValueError("Publication changed during Ontop query")
        return dict(evidence, csv=csv)
    return dict(evidence, definition=spec)
