"""Generate revision-bound stage lineage without exporting SQL or row values."""

from __future__ import annotations

import hashlib
import json
import typing
from functools import lru_cache
from pathlib import Path

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import Scope, build_scope

from pipelines.common.product_layout import STAGES, read_files, workspace_file

ROW_CLAUSES = ("where", "having", "qualify", "group", "order", "joins", "distinct")
UNSUPPORTED_CLAUSES = ("pivots", "windows", "sample", "match", "into", "laterals", "connect", "operation_modifiers")


def _entry(
    value: typing.Iterable[tuple[str, str]], controls: typing.Iterable[tuple[str, str]], known: bool
) -> dict[str, typing.Any]:
    """Encode a deterministic column result without SQL expressions or diagnostics."""

    def edges(items: typing.Iterable[tuple[str, str]]) -> list[dict[str, str]]:
        """Represent physical origins as separate table and column identifiers."""
        return [{"table": table, "column": name} for table, name in sorted(items)]

    return {"status": "resolved" if known else "unknown", "value": edges(value), "row_control": edges(controls)}


def query_lineage(sql: str, schema: dict[str, typing.Any], outputs: typing.Iterable[str]) -> dict[str, typing.Any]:
    """Resolve value and conservative row-control edges for a supported SELECT."""
    try:
        expressions = sqlglot.parse(sql, read="duckdb")
        if len(expressions) != 1 or not isinstance(expressions[0], exp.Select):
            raise ValueError("Not one supported SELECT")
        tree = qualify(expressions[0], dialect="duckdb", schema=schema, identify=False)
        scope = build_scope(tree)
        if scope is None:
            raise ValueError("No SQL scope")
    except (SqlglotError, ValueError, RecursionError):
        return {"inputs": sorted(schema), "columns": {name: _entry(set(), set(), False) for name in outputs}}
    active: set[tuple[int, str]] = set()

    def refs(nodes: typing.Iterable[exp.Expression], context: Scope) -> tuple[set[tuple[str, str]], bool]:
        """Resolve local column references; treat inner or opaque expressions as unknown."""
        origins: set[tuple[str, str]] = set()
        known = True
        for node in nodes:
            for part in node.walk(prune=lambda item: isinstance(item, exp.Query)):
                if isinstance(part, (exp.Query, exp.Anonymous)):
                    known = False
                if not isinstance(part, exp.Column):
                    continue
                source = context.sources.get(part.table)
                if isinstance(source, Scope):
                    if (id(source), part.name) in active:
                        known = False
                        continue
                    edges, resolved = projection(source, part.name)
                    origins.update(edges)
                    known &= resolved
                elif (
                    isinstance(source, exp.Table)
                    and not (source.catalog or source.db)
                    and part.name in schema.get(source.name, {})
                ):
                    origins.add((source.name, part.name))
                else:
                    known = False
        return origins, known

    @lru_cache(maxsize=None)
    def projection(context: Scope, name: str) -> tuple[set[tuple[str, str]], bool]:
        """Trace a uniquely named projection through table qualifiers and CTE outputs."""
        selected = [node for node in context.expression.selects if node.alias_or_name == name]
        if not isinstance(context.expression, exp.Select) or len(selected) != 1 or selected[0].is_star:
            return set(), False
        key = (id(context), name)
        active.add(key)
        try:
            return refs(selected, context)
        finally:
            active.remove(key)

    def controls(root: Scope) -> tuple[set[tuple[str, str]], bool]:
        """Collect relation-wide predicates and row-routing dependencies from selected scopes."""
        pending, seen = [root], set()
        origins: set[tuple[str, str]] = set()
        known = True
        while pending:
            context = pending.pop()
            if id(context) in seen:
                continue
            seen.add(id(context))
            expression = context.expression
            if not isinstance(expression, exp.Select) or any(expression.args.get(key) for key in UNSUPPORTED_CLAUSES):
                known = False
                continue
            nodes = []
            for key in ROW_CLAUSES:
                value = expression.args.get(key)
                if value is not None:
                    nodes.extend(value if isinstance(value, list) else [value])
            # Plain DISTINCT compares every projection, so they determine output rows.
            if expression.args.get("distinct"):
                nodes.extend(expression.selects)
            edges, resolved = refs(nodes, context)
            origins.update(edges)
            known &= resolved
            for _, source in context.selected_sources.values():
                if isinstance(source, Scope):
                    pending.append(source)
                elif not isinstance(source, exp.Table) or source.name not in schema or source.catalog or source.db:
                    known = False
        return origins, known

    try:
        row_edges, row_known = controls(scope)
        columns = {}
        for name in outputs:
            value, known = projection(scope, name)
            columns[name] = _entry(value, row_edges, known and row_known)
    except (SqlglotError, ValueError, RecursionError):
        columns = {name: _entry(set(), set(), False) for name in outputs}
    return {"inputs": sorted(schema), "columns": columns}


def build_lineage(candidate: Path, contract: dict[str, typing.Any]) -> dict[str, typing.Any]:
    """Describe raw, trusted and refined SQL from the exact validated candidate files."""
    candidate = Path(candidate).resolve()
    definitions = read_files(candidate, contract)
    name = contract["id"]
    schemas = {
        f"incoming_{name}": contract["columns"],
        f"raw_{name}": contract["columns"],
        f"trusted_{name}": contract["columns"],
        f"refined_{name}": contract["output"]["columns"],
    }
    models, layers = {}, {}
    predecessor = f"incoming_{name}"
    for stage in STAGES:
        table = f"{stage}_{name}"
        path = f"pipelines/{stage}/{name}/transform.sql"
        models[path] = (
            definitions[path] if path in definitions else workspace_file(candidate, path).read_bytes().decode("utf-8")
        )
        layers[stage] = {
            "table": table,
            **query_lineage(models[path], {predecessor: schemas[predecessor]}, schemas[table]),
        }
        predecessor = table
    fingerprint = hashlib.sha256(json.dumps([contract, models], ensure_ascii=False).encode()).hexdigest()
    result = {"version": 1, "product": name, "fingerprint": fingerprint, "layers": layers}
    source = contract["source"]
    if source["kind"] == "pipeline":
        result["upstream"] = {
            "product": source["product"],
            "layer": source["layer"],
            "columns": {name: name for name in contract["columns"]},
        }
    return result
