"""Compile a multi-product semantic package against one confirmed DuckDB snapshot."""

from __future__ import annotations

import hashlib
import json
import re
from argparse import Namespace
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import duckdb
import sqlglot
from sqlglot import exp
from sqlglot.optimizer.scope import traverse_scope

from adapters.duckdb_analytics import checked_select, connect, quote
from adapters.publication import visible_report
from harness.contracts import identifier, mapping, pipeline_tags
from harness.metadata import parse_yaml
from pipelines.common import release
from pipelines.common.product_layout import workspace_file
from watermark_project import knowledge, operations

OPERATORS = ("sum", "distinct", "difference", "ratio", "add")


def names(values: object, label: str) -> list[str]:
    """Reject empty, duplicated or non-identifier field lists."""
    if not isinstance(values, list) or not values or len({identifier(v) for v in values}) != len(values):
        raise ValueError(f"Expected a nonempty list of distinct identifiers for {label}")
    return values


def bindings(data: Path, products: dict) -> dict:
    """Match declared identities and owners to confirmed non-PII releases."""
    if not isinstance(products, dict) or not products:
        raise ValueError("Declare at least one product")
    result: dict = {}
    entities: set[str] = set()
    for name, p in products.items():
        identifier(name)
        mapping(p, ("key", "owner", "entity"), name, ("links",))
        entity = p["entity"]
        if not isinstance(entity, str) or not re.fullmatch("[A-Z][A-Za-z0-9]*", entity) or entity in entities:
            raise ValueError("Each product needs a unique class name")
        entities.add(entity)
        key, manifest = operations.active(data, name)
        if not key or not manifest:
            raise ValueError(f"No active release for {name}")
        contract = release.validate_manifest(manifest)
        tags = pipeline_tags(contract)
        output = contract["output"]
        if (
            contract["id"] != name
            or tags["contains_pii"] is not False
            or not tags["owner"]
            or tags["owner"] != p["owner"]
            or output["key"] != [identifier(p["key"])]
        ):
            raise ValueError(f"Review the owner, classification and key for {name}")
        report = operations.confirm(data, name, key)
        result[name] = dict(**p, release=key, run=report["run"], rows=report["row_count"], columns=output["columns"])
    return result


def validate_links(db: duckdb.DuckDBPyConnection, products: dict) -> None:
    """Check physical keys and total many-to-one joins before describing them in RDF."""
    for name, p in products.items():
        table = quote("refined_" + name)
        key = quote(p["key"])
        report = visible_report(db, name)
        if not report or report["run"] != p["run"] or report["release_id"] != p["release"]:
            raise ValueError(f"Publication changed for {name}")
        actual = db.execute(f"SELECT count(*), count(distinct {key}) FROM {table}").fetchall()[0]
        if actual != (p["rows"], p["rows"]):
            raise ValueError(f"Wrong grain or missing rows for {name}")
        links = p.get("links", {})
        if not isinstance(links, dict):
            raise ValueError(f"Expected a link map for {name}")
        for field, parent in links.items():
            target = products.get(identifier(parent))
            if not target or p["columns"].get(field) != target["columns"][target["key"]]:
                raise ValueError(f"Unknown or incompatible relationship for {name}.{field}")
            missing = db.execute(
                f"SELECT count(*) FROM {table} c ANTI JOIN {quote('refined_' + parent)} p ON c.{quote(field)}=p.{quote(target['key'])}"
            ).fetchall()[0][0]
            if missing:
                raise ValueError(f"{missing} unmatched keys at {name}.{field}")


def model_sql(db: duckdb.DuckDBPyConnection, name: str, model: dict, text: str, products: dict, models: dict) -> dict:
    """A model must cover its anchor exactly once, including after every join."""
    mapping(model, ("key", "sources", "dimensions", "anchor"), name, ("latest",))
    key = identifier(model["key"])
    dims = names(model["dimensions"], "dimensions")
    sources = names(model["sources"], "sources")
    if name in products or not set(sources) <= products.keys() | models.keys():
        raise ValueError(f"Unknown, duplicate or forward model reference in {name}")
    anchor = identifier(model["anchor"])
    if anchor not in products or products[anchor]["key"] != key:
        raise ValueError(f"Anchor must identify exactly one published key for {name}")
    relations = {("refined_" if s in products else "model_") + s for s in sources}
    sql = checked_select(text, name, relations)
    node = sqlglot.parse_one(sql, read="duckdb")
    used = {
        source.name
        for scope in traverse_scope(node)
        for _, source in scope.selected_sources.values()
        if isinstance(source, exp.Table)
    }
    if relations != used:
        raise ValueError(f"Declared sources differ from the SQL in {name}")
    parents = [f"model_{s} AS ({models[s]['sql']})" for s in sources if s in models]
    if parents:
        sql = f"WITH {', '.join(parents)} SELECT * FROM ({sql}) AS current_model"
    fields = [(col[0], col[1]) for col in db.execute(f"DESCRIBE ({sql})").fetchall()]
    columns = dict(fields)
    if len(fields) != len(columns) or not {key, *dims} <= columns.keys():
        raise ValueError(f"Missing or duplicate model fields for {name}")
    grain = quote(key)
    table = quote("refined_" + anchor)
    expected = f"SELECT {grain} FROM {table}"
    if "latest" in model:
        day = quote(identifier(model["latest"]))
        expected += f" WHERE {day}=(SELECT max({day}) FROM {table})"
    mismatch = db.execute(f"""WITH actual_keys AS (SELECT {grain} FROM ({sql})), expected_keys AS ({expected})
        SELECT EXISTS((FROM actual_keys EXCEPT ALL FROM expected_keys) UNION ALL (FROM expected_keys EXCEPT ALL FROM actual_keys))""").fetchall()[
        0
    ][0]
    if mismatch:
        raise ValueError(f"Model {name} changed the grain or lost keys from {anchor}")
    return dict(**model, sql=sql, columns=columns)


def expressions(metrics: dict, models: dict) -> dict:
    """Resolve an acyclic metric graph. Ratios divide aggregate values inside each group."""
    resolved: dict = {}

    def visit(name: str, ancestors: tuple[str, ...] = ()) -> dict:
        """Compile each metric once and retain its immediate mathematical inputs."""
        if name in ancestors or name not in metrics:
            raise ValueError(f"Cyclic or missing metric dependency {name}")
        if name in resolved:
            return resolved[name]
        spec = metrics[identifier(name)]
        mapping(spec, ("model", "owner", "unit", "description"), name, (*OPERATORS, "aliases"))
        model = models.get(identifier(spec["model"]))
        if not model or not all(isinstance(spec[f], str) and spec[f].strip() for f in ("owner", "unit", "description")):
            raise ValueError(f"Expected model, owner, unit and description for {name}")
        aliases = spec.get("aliases", [])
        if not isinstance(aliases, list) or not all(isinstance(x, str) and x.strip() for x in aliases):
            raise ValueError("Aliases must be phrases")
        ops = [op for op in OPERATORS if op in spec]
        if len(ops) != 1:
            raise ValueError(f"Choose one supported operator for {name}")
        op = ops[0]
        inputs: list[str] = []
        if op in ("sum", "distinct"):
            field = identifier(spec[op])
            kind = model["columns"].get(field)
            if not kind or (op == "sum" and not kind.startswith(("INTEGER", "BIGINT", "HUGEINT", "DECIMAL", "DOUBLE"))):
                raise ValueError(f"Invalid measure {field} for {name}")
            expression = ("SUM(" if op == "sum" else "COUNT(DISTINCT ") + quote(field) + ")"
        else:
            inputs = names(spec[op], op)
            if len(inputs) < 2 or (op == "ratio" and len(inputs) != 2):
                raise ValueError(f"Invalid operands for {op}")
            terms = [visit(parent, (*ancestors, name)) for parent in inputs]
            if any(t["model"] != spec["model"] or (op != "ratio" and t["unit"] != spec["unit"]) for t in terms):
                raise ValueError(f"Incompatible model or unit in {name}")
            parts = [t["expression"] for t in terms]
            if op == "ratio":
                expression = f"({parts[0]} / NULLIF({parts[1]}, 0))"
            else:
                expression = "(" + (" - " if op == "difference" else " + ").join(parts) + ")"
        resolved[name] = dict(**spec, expression=expression, inputs=inputs, operator=op)
        return resolved[name]

    for name in metrics:
        visit(name)
    return resolved


def build(root: Path, data: Path, name: str) -> dict:
    """Validate every input before returning the portable catalog and generated SQL."""
    folder = workspace_file(root, f"semantic/{identifier(name)}/bundle.yaml").parent
    spec = parse_yaml((folder / "bundle.yaml").read_text())
    mapping(spec, ("version", "models", "metrics"), name)
    if (
        type(spec["version"]) is not int
        or spec["version"] < 1
        or any(not isinstance(spec[k], dict) or not spec[k] for k in ("models", "metrics"))
    ):
        raise ValueError("Expected a positive version and nonempty models and metrics")
    products = bindings(data, parse_yaml(workspace_file(folder, "products.yaml").read_text()))
    models: dict = {}
    with connect(release.product_paths(data)[1], read_only=True) as db:
        db.begin()
        validate_links(db, products)
        for key, model in spec["models"].items():
            text = workspace_file(folder, identifier(key) + ".sql").read_text()
            models[key] = model_sql(db, key, model, text, products, models)
        metrics = expressions(spec["metrics"], models)
        for key, m in models.items():
            terms = [v["expression"] for v in metrics.values() if v["model"] == key]
            if terms:
                db.execute(f"SELECT {', '.join(terms)} FROM ({m['sql']})").fetchall()
    return dict(name=name, version=spec["version"], products=products, models=models, metrics=metrics)


def measure(db: duckdb.DuckDBPyConnection, catalog: dict, metric: str, group: str, condition: str) -> dict:
    """Bind only values supplied by a user. Names come exclusively from the compiled contract."""
    m = catalog["metrics"].get(metric)
    if not m:
        raise ValueError("Unknown metric")
    model = catalog["models"][m["model"]]
    dims = names(group.split(","), "groups") if group else []
    field, sep, value = condition.partition("=")
    if (condition and not sep) or not set(dims + ([field] if condition else [])) <= set(model["dimensions"]):
        raise ValueError("Unsupported group or filter. Use a declared dimension=value")
    columns = ", ".join(map(quote, dims))
    sql = f"SELECT {columns + ', ' if columns else ''}{m['expression']} AS {quote(metric)} FROM ({model['sql']})"
    if condition:
        sql += f" WHERE {quote(field)} = ?"
    if dims:
        sql += f" GROUP BY {columns} ORDER BY {columns}"
    params = [value] if condition else []
    rows = db.execute(sql, params).fetchall()
    return dict(
        sql=sql,
        params=params,
        columns=[*dims, metric],
        rows=[[float(v) if isinstance(v, Decimal) else v for v in row] for row in rows],
    )


def execute(root: Path, data: Path, args: Namespace) -> dict:
    """Write immutable artifacts or execute the exact checked package on matching reports."""
    catalog = build(root, data, args.name)
    content = json.dumps(catalog, sort_keys=True, indent=2) + "\n"
    revision = hashlib.sha256(content.encode()).hexdigest()
    result: dict[str, Any] = dict(
        revision=revision,
        metrics=len(catalog["metrics"]),
        products=len(catalog["products"]),
        models=len(catalog["models"]),
    )
    target = workspace_file(root, f".watermark/bundles/{args.name}/{revision}/catalog.json").parent
    if args.action == "compile":
        files = {"catalog.json": content, **knowledge.artifacts(catalog)}
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists():
            with TemporaryDirectory(dir=target.parent) as folder:
                for file, text in files.items():
                    (Path(folder) / file).write_text(text)
                Path(folder).rename(target)
        for file, text in files.items():
            if (target / file).read_text() != text:
                raise ValueError(f"Existing compiled artifact differs: {file}")
        return dict(**result, folder=str(target.relative_to(root)))
    if not (target / "catalog.json").exists() or (target / "catalog.json").read_text() != content:
        raise ValueError("Compile this version and its confirmed sources first")
    with connect(release.product_paths(data)[1], read_only=True) as db:
        db.begin()
        validate_links(db, catalog["products"])
        return dict(**result, **measure(db, catalog, args.metric, args.group_by, args.filter))
