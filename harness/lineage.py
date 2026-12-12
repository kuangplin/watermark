"""Generate revision-bound stage lineage without exporting SQL or row values."""

import hashlib
import json
from pathlib import Path
from functools import lru_cache

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import Scope, build_scope

from pipelines.common.product_layout import STAGES, product_files, revision_for_files

ROW_CLAUSES = ("where", "having", "qualify", "group", "order", "joins", "distinct")
UNSUPPORTED_CLAUSES = ("pivots", "windows", "sample", "match", "into", "laterals", "connect", "operation_modifiers")


def _entry(value, controls, known):
    """Encode a deterministic column result without SQL expressions or diagnostics."""

    def edges(items):
        """Represent physical origins as separate table and column identifiers."""
        return [{"table": table, "column": name} for table, name in sorted(items)]

    return {"status": "resolved" if known else "unknown", "value": edges(value), "row_control": edges(controls)}


def query_lineage(sql, schema, outputs):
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
    # Cache only within this query. A repeated active projection is a cycle.
    active: set[tuple[int, str]] = set()

    def refs(nodes, context):
        """Use this query's source schema and recursion guard for both kinds of dependency."""
        return _references(nodes, context, schema, active, projection)

    @lru_cache(maxsize=None)
    def projection(context, name):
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

    try:
        row_edges, row_known = _row_controls(scope, schema, refs)
        columns = {}
        for name in outputs:
            value, known = projection(scope, name)
            columns[name] = _entry(value, row_edges, known and row_known)
    except (SqlglotError, ValueError, RecursionError):
        columns = {name: _entry(set(), set(), False) for name in outputs}
    return {"inputs": sorted(schema), "columns": columns}


def _references(nodes, context, schema, active, projection):
    """Resolve local column references and treat inner or opaque expressions as unknown."""
    origins, known = set(), True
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


def _row_controls(root, schema, refs):
    """Collect relation-wide predicates and row-routing dependencies from selected scopes."""
    pending, seen = [root], set()
    origins, known = set(), True
    while pending:
        context = pending.pop()
        if id(context) in seen:
            continue
        seen.add(id(context))
        expression = context.expression
        if not isinstance(expression, exp.Select) or any(expression.args.get(key) for key in UNSUPPORTED_CLAUSES):
            known = False
            continue
        edges, resolved = refs(_row_expressions(expression), context)
        origins.update(edges)
        known &= resolved
        for _, source in context.selected_sources.values():
            if isinstance(source, Scope):
                pending.append(source)
            elif not isinstance(source, exp.Table) or source.name not in schema or source.catalog or source.db:
                known = False
    return origins, known


def _row_expressions(expression: exp.Select) -> list[exp.Expression]:
    """Collect clauses that can change which rows contribute to every output column."""
    nodes: list[exp.Expression] = []
    for key in ROW_CLAUSES:
        value = expression.args.get(key)
        if value is not None:
            nodes.extend(value if isinstance(value, list) else [value])
    # DISTINCT compares projected values, so they also affect row membership.
    if expression.args.get("distinct"):
        nodes.extend(expression.selects)
    return nodes


def build_lineage(candidate, contract):
    """Describe raw, trusted and refined SQL from the exact validated candidate files."""
    candidate = Path(candidate).resolve()
    definitions = product_files(candidate, contract)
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
        models[path] = definitions[path]
        layers[stage] = {
            "table": table,
            **query_lineage(models[path], {predecessor: schemas[predecessor]}, schemas[table]),
        }
        predecessor = table
    fingerprint = hashlib.sha256(json.dumps([contract, models], ensure_ascii=False).encode()).hexdigest()
    result = {"version": 1, "product": name, "fingerprint": fingerprint, "layers": layers}
    result["product_revision"] = revision_for_files(definitions, contract)
    source = contract["source"]
    if source["kind"] == "pipeline":
        result["upstream"] = {
            "product": source["product"],
            "layer": source["layer"],
            "columns": {name: name for name in contract["columns"]},
        }
    return result
