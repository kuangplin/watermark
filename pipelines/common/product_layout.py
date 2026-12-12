"""Version-two product bundles and their contract-derived, layer-local definitions."""

import hashlib
import json
from typing import Any
import re
from pathlib import Path

from harness.contracts import check_deadline, validate_sla, identifier, mapping, modules, read_contract, validate
from pipelines.common.source_formats import WATCH_SUFFIXES
from harness.metadata import equivalent, parse_yaml, resolve_file, yaml_text


STAGES = ("raw", "trusted", "refined")


def layer_schema(contract, stage, metadata):
    """Resolve requiredness against the approved, ordered column names and types."""
    spec = contract["output"] if stage == "refined" else contract
    columns = spec["columns"]
    if "schema" not in metadata:
        return {name: {"type": kind, "required": True} for name, kind in columns.items()}
    schema = metadata["schema"]
    mapping(schema, columns, f"{stage} schema")
    for column, kind in columns.items():
        field = schema[column]
        mapping(field, ["type", "required"], f"{stage} schema.{column}")
        if field["type"] != kind or type(field["required"]) is not bool:
            raise ValueError(f"{stage} schema.{column} must declare type {kind} and boolean required")
        if stage != "refined" and column in contract.get("corrections", {}).values() and not field["required"]:
            raise ValueError(f"{stage} corrections column {column} must be required")
        if column in spec["key"] and not field["required"]:
            raise ValueError(f"{stage} key column {column} must be required")
    return {column: schema[column] for column in columns}


def layer_checks(metadata):
    """Validate check identifiers and canonical paths within this layer."""
    checks = metadata.get("custom_checks", [])
    if not isinstance(checks, list):
        raise ValueError("custom_checks must be a list")
    names, paths = set(), set()
    for check in checks:
        mapping(check, ["name", "sql"], "custom check")
        name = identifier(check["name"])
        if name in {"layer_check", "schema_columns", "source_reconciliation"} or name.startswith(
            ("schema_type_", "schema_required_")
        ):
            raise ValueError(f"Reserved custom check name: {name}")
        sql = check["sql"]
        if not isinstance(sql, str) or not sql.startswith("checks/") or not sql.endswith(".sql"):
            raise ValueError("Custom check sql must be a relative checks/*.sql path")
        identifier(sql[len("checks/") : -len(".sql")])
        if name in names or sql in paths:
            raise ValueError(f"Duplicate custom check name or path: {name}, {sql}")
        names.add(name)
        paths.add(sql)
    return checks


def custom_check_paths(contract, files):
    """List only checked, layer-local SQL references before materializing a bundle."""
    paths = set()
    for stage in STAGES:
        folder = f"pipelines/{stage}/{contract['id']}"
        metadata = parse_yaml(files[f"{folder}/layer.yaml"])
        if not isinstance(metadata, dict):
            raise ValueError(f"{folder}/layer.yaml must be a mapping")
        for check in layer_checks(metadata):
            paths.add(f"{folder}/{check['sql']}")
    return paths


def _schema_sql(contract, stage, schema, *, legacy=False):
    """Generate the layer table declaration from ordered contract columns."""
    table = f"{stage}_{contract['id']}"
    fields = ",\n    ".join(
        f'"{column}" {field["type"]}' + (" NOT NULL" if field["required"] else "") for column, field in schema.items()
    )
    ddl = f'CREATE TABLE IF NOT EXISTS "{table}" (\n    {fields}\n);\n'
    required = [f'"{column}" IS NULL' for column, field in schema.items() if field["required"]]
    predicates = list(required)
    clause = "WHERE" if stage == "raw" else "QUALIFY"
    if stage != "raw":
        spec = contract["output"] if stage == "refined" else contract
        key = ", ".join(f'"{column}"' for column in spec["key"])
        predicates.append(f"COUNT(*) OVER (PARTITION BY {key}) > 1")

    if legacy:
        conditions = " OR ".join(required)
        if stage != "raw":
            conditions += "\n    OR " + predicates[-1]
        return ddl, f'SELECT *\nFROM "{table}"\n{clause} {conditions};\n'

    purpose = (
        "Find rows missing required source fields."
        if stage == "raw"
        else "Find rows with missing required fields or duplicate keys."
    )
    conditions = "\n    OR ".join(predicates)
    separator = "\n    " if len(predicates) > 1 else " "
    checks = f'-- {purpose}\nSELECT *\nFROM "{table}"\n{clause}{separator}{conditions};\n'
    return f"-- Create {table} with the column types and nullability approved for this layer.\n" + ddl, checks


def effective_layer_sql(contract, stage, metadata, ddl_text, checks_text):
    """Accept factory SQL from the original registration or the declared layer schema."""
    effective = _schema_sql(contract, stage, layer_schema(contract, stage, metadata))
    defaults = _schema_sql(contract, stage, layer_schema(contract, stage, {}))
    # Compare exact factory renderings, including bytes archived before SQL documentation was required.
    legacy_defaults = _schema_sql(contract, stage, layer_schema(contract, stage, {}), legacy=True)
    legacy_schema = _schema_sql(contract, stage, layer_schema(contract, stage, metadata), legacy=True)
    for filename, actual, variants in zip(
        ("ddl.sql", "checks.sql"), (ddl_text, checks_text), zip(defaults, effective, legacy_defaults, legacy_schema)
    ):
        if actual not in variants:
            raise ValueError(f"{stage}_{contract['id']} product definition differs from approved contract: {filename}")
    return effective


def layer_retry(metadata):
    """Validate optional task retry overrides before admitting a layer to a release."""
    policy = metadata.get("retry", {})
    if not isinstance(policy, dict) or set(policy) - {"count", "delay_seconds", "exponential_backoff"}:
        raise ValueError("Invalid layer retry settings")
    for key, minimum in (("count", 0), ("delay_seconds", 1)):
        if key in policy and (type(policy[key]) is not int or policy[key] < minimum):
            raise ValueError(f"retry.{key} must be an integer >= {minimum}")
    if "exponential_backoff" in policy and type(policy["exponential_backoff"]) is not bool:
        raise ValueError("retry.exponential_backoff must be boolean")
    return policy


def validate_expectations(contract, stage, metadata):
    """Admit deadlines and interval-named file watches only on compatible input layers."""
    if "sla" in metadata:
        validate_sla(metadata["sla"])
    if "outbox" in metadata:
        if stage != "raw" or contract["source"]["kind"] != "sqlite":
            raise ValueError("outbox requires a raw SQLite source")
        options = metadata["outbox"]
        mapping(options, [], "outbox", ("state_table", "current_table", "cursor", "captured_at", "batch_size"))
        for key, value in options.items():
            if key != "batch_size":
                identifier(value)
            elif type(value) is not int or value < 1:
                raise ValueError("outbox.batch_size must be a positive integer")
            elif "source_control" in metadata:
                raise ValueError("Source reconciliation requires an unbounded outbox drain")
    if "source_control" in metadata:
        if stage != "raw" or contract["source"]["kind"] != "sqlite":
            raise ValueError("source_control requires a raw SQLite source")
        control = metadata["source_control"]
        mapping(control, ["relation", "partition", "required"], "source_control")
        identifier(control["relation"])
        columns = contract["output"]["columns"]
        if columns.get(identifier(control["partition"])) != "VARCHAR":
            raise ValueError("source_control.partition must name a VARCHAR output column")
        required = control["required"]
        if (
            not isinstance(required, list)
            or not required
            or not all(isinstance(v, str) and v.strip() for v in required)
        ):
            raise ValueError("source_control.required must list nonempty partition values")
    if "file_watch" not in metadata:
        return
    if stage != "raw" or contract["source"]["kind"] not in WATCH_SUFFIXES:
        raise ValueError("file_watch requires a raw file source")
    watch = metadata["file_watch"]
    mapping(watch, ["pattern", "deadline_seconds"], "file_watch", ["on_late"])
    check_deadline(watch, "file_watch")
    pattern = watch["pattern"]
    if (
        not isinstance(pattern, str)
        or not re.fullmatch(r"(?:[a-zA-Z0-9_.-]|%[YmdHMSj])+", pattern)
        or pattern in (".", "..")
    ):
        raise ValueError("file_watch.pattern must be a basename using supported UTC date fields")
    if watch.get("on_late", "wait") not in ("wait", "fail"):
        raise ValueError("file_watch.on_late must be wait or fail")


def dag_source(name, stage, schedule, retry=None, file_watch=None):
    """Render a standalone scheduler entry point from verified metadata."""
    options = f"    retry={retry!r},\n" if retry else ""
    if file_watch:
        options += f"    file_watch={file_watch!r},\n"
    arguments = "\n".join(f"        {json.dumps(key)}: {json.dumps(value)}," for key, value in schedule.items())
    return (
        f'"""Airflow DAG for the {stage}_{name} product."""\n\n'
        "from pipelines.common.product_dags import make_dag\n\n"
        f'dag = make_dag(\n    "{name}",\n    "{stage}",\n    {{\n{arguments}\n    }},\n{options})\n'
    )


def generated_files(contract, schemas=None):
    """Return the factory-owned definitions. Workers author the two downstream SELECTs."""
    validate(contract)
    name = contract["id"]
    index = {"version": 2, "pipeline": name, "contract": f"contracts/{name}/contract.yaml", "layers": {}}
    files = {}
    previous = "incoming"
    for stage in STAGES:
        folder = f"pipelines/{stage}/{name}"
        table = f"{stage}_{name}"
        source = f"{previous}_{name}"
        metadata = f"{folder}/layer.yaml"
        index["layers"][stage] = metadata
        spec = contract["output"] if stage == "refined" else contract
        schema = layer_schema(contract, stage, {"schema": schemas[stage]} if schemas and stage in schemas else {})
        columns = [f'"{column}"' for column in spec["columns"]]
        files[f"{folder}/ddl.sql"], files[f"{folder}/checks.sql"] = _schema_sql(contract, stage, schema)
        if stage == "raw":
            configured = contract.get("schedule", {"cron": "0 0 * * *", "timezone": "UTC"})
            schedule = {"cron": configured["cron"], "timezone": configured["timezone"]}
            selection = ",\n    ".join(columns)
            select = f"SELECT\n    {selection}" if len(columns) > 1 else f"SELECT {selection}"
            files[f"{folder}/transform.sql"] = (
                f'-- Copy approved source fields into {table} in contract order.\n{select}\nFROM "{source}";\n'
            )
        else:
            schedule = {"upstream_dag": f"{name}_{previous}", "on": "success"}
        files[f"{folder}/dag.py"] = dag_source(name, stage, schedule)
        files[metadata] = yaml_text(
            {
                "version": 2,
                "pipeline": name,
                "layer": stage,
                "relation": table,
                "input": source,
                "dag_id": f"{name}_{stage}",
                "schedule": schedule,
                "schema": schema,
                "dag": "dag.py",
                "ddl": "ddl.sql",
                "transform": "transform.sql",
                "checks": "checks.sql",
            }
        )
        previous = stage
    files[f"pipelines/manifests/{name}.yaml"] = yaml_text(index)
    return files


def workspace_file(root, relative):
    """Reject linked path components, including broken links, and non-file targets."""
    relative = Path(relative)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError(f"Expected a workspace-relative product path: {relative}")
    path = root / relative
    if path.resolve() != path:
        raise ValueError(f"Unexpected symlink in product path: {relative}")
    if path.exists() and not path.is_file():
        raise ValueError(f"Expected a regular product file: {relative}")
    return path


def read_files(root, contract, *, initialize=False, require_models=True):
    """Read validated factory files. Initial registration may fill missing definitions."""
    root = Path(root).resolve()
    expected = generated_files(contract)
    name = contract["id"]
    contract_name = f"contracts/{name}/contract.yaml"
    manifest_name = f"pipelines/manifests/{name}.yaml"
    # A second metadata format would leave readers with competing definitions.
    for relative in (contract_name, manifest_name):
        if resolve_file(root / relative) != root / relative:
            raise ValueError(f"Expected canonical version 2 metadata path: {relative}")
    approved = workspace_file(root, contract_name)
    if approved.exists():
        registered = read_contract(approved)
        if (
            registered != contract
            or list(registered["columns"]) != list(contract["columns"])
            or list(registered["output"]["columns"]) != list(contract["output"]["columns"])
        ):
            raise ValueError(f"Registered contract differs from supplied contract: {contract_name}")
    elif not initialize:
        raise ValueError(f"Missing product contract: {contract_name}")

    files = {}
    for relative, content in expected.items():
        path = workspace_file(root, relative)
        if not path.exists():
            if not initialize:
                raise ValueError(f"Missing product definition: {relative}")
            files[relative] = content
            continue
        actual = path.read_bytes().decode("utf-8")
        if path.name == "layer.yaml":
            metadata = parse_yaml(actual)
            if not isinstance(metadata, dict):
                raise ValueError(f"Layer definition must be a mapping: {relative}")
            defined = parse_yaml(content)
            stage = defined["layer"]
            defined["schema"] = layer_schema(contract, stage, metadata)
            metadata.setdefault("schema", defined["schema"])
            validate_expectations(contract, stage, metadata)
            metadata.pop("sla", None)
            metadata.pop("file_watch", None)
            metadata.pop("source_control", None)
            metadata.pop("outbox", None)
            layer_retry(metadata)
            metadata.pop("retry", None)
            layer_checks(metadata)
            metadata.pop("custom_checks", None)
            matches = equivalent(metadata, defined)
        elif path.suffix == ".yaml":
            matches = equivalent(parse_yaml(actual), parse_yaml(content))
        else:
            matches = path.name in ("ddl.sql", "checks.sql") or actual == content
        if path.name == "transform.sql":
            selection = ",\n    ".join(f'"{column}"' for column in contract["columns"])
            matches = (
                matches or actual == f'SELECT\n    {selection}\nFROM "incoming_{name}";\n'
            )  # Archived raw transforms predate the purpose comment.
        if path.name == "dag.py" and not matches:
            stage = path.parent.parent.name
            schedule = parse_yaml(expected[str(Path(relative).with_name("layer.yaml"))])["schedule"]
            legacy = (
                f'"""Airflow DAG for the {stage}_{name} product."""\n'
                "from pipelines.common.product_dags import make_dag\n\n"
                f'dag = make_dag("{name}", "{stage}", {schedule!r})\n'
            )
            matches = actual in (legacy, legacy.replace("pipelines.common.product_dags", "environment.product_dags"))
        if not matches:
            raise ValueError(f"Product definition differs from approved contract: {relative}")
        files[relative] = actual

    for stage in STAGES:
        folder = f"pipelines/{stage}/{name}"
        metadata = parse_yaml(files[f"{folder}/layer.yaml"])
        effective_layer_sql(contract, stage, metadata, files[f"{folder}/ddl.sql"], files[f"{folder}/checks.sql"])
    for relative in sorted(custom_check_paths(contract, files)):
        path = workspace_file(root, relative)
        if not path.is_file():
            raise ValueError(f"Missing product custom check: {relative}")
        files[relative] = path.read_bytes().decode("utf-8")

    for relative in modules(contract).values():
        path = workspace_file(root, relative)
        if require_models and not initialize and not path.exists():
            raise ValueError(f"Missing product transformation: {relative}")
    return files


def product_files(root: Path, contract: dict[str, Any]) -> dict[str, str]:
    """Read the validated layer definitions and worker SQL once for a revision."""
    root = root.resolve()
    files = read_files(root, contract)
    for path in modules(contract).values():
        files[path] = workspace_file(root, path).read_bytes().decode("utf-8")
    return files


def revision_for_files(files: dict[str, str], contract: dict[str, Any]) -> str:
    """Keep local revision IDs compatible with deliveries that used text-mode model reads."""
    data = dict(files)
    for path in modules(contract).values():
        data[path] = files[path].replace("\r\n", "\n").replace("\r", "\n")
    payload = {
        **data,
        "input_order": list(contract["columns"]),
        "output_order": list(contract["output"]["columns"]),
        "contract": contract,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
