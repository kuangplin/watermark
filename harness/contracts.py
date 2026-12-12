"""Approved pipeline contracts and their versioned SQL module paths."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

import json
import re
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from croniter import croniter

from harness.metadata import parse_yaml, resolve_file
from pipelines.common.source_formats import SOURCE_KINDS

IDENTIFIER = re.compile(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)*\Z")
TAG = re.compile(r"[a-z][a-z0-9]*(?:[-_][a-z0-9]+)*\Z")
TYPES = {"VARCHAR", "BIGINT", "DATE", "BOOLEAN"}
PII_BASIS = {
    "direct_identifier": "pii",
    "indirect_identifier": "pii",
    "reviewed_non_identifying": "non_pii",
    "unknown": "unclassified",
}


def identifier(value: object) -> str:
    """Validate an identifier before using it in paths or SQL."""
    if not isinstance(value, str) or len(value) > 63 or not IDENTIFIER.fullmatch(value):
        raise ValueError(f"Expected a lowercase SQL identifier, got {value!r}")
    return value


def mapping(value: object, required: Iterable[str], label: str, optional: Iterable[str] = ()) -> None:
    """Check a mapping for missing, unexpected and optional fields."""
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be an object")
    missing = set(required) - value.keys()
    unknown = value.keys() - set(required) - set(optional)
    if missing or unknown:
        raise ValueError(f"{label}: missing {sorted(missing)}, unknown {sorted(unknown)}")


def check_deadline(settings, label):
    """Require a positive integer deadline offset in seconds."""
    value = settings["deadline_seconds"]
    if type(value) is not int or not 0 < value <= 315360000:
        raise ValueError(f"{label}.deadline_seconds must be between one second and ten years")


def validate_sla(settings):
    """Validate an interval-relative product or layer completion objective."""
    mapping(settings, ["deadline_seconds"], "sla")
    check_deadline(settings, "sla")


def fields(columns: object, key: object, label: str) -> None:
    """Validate column names and types in their declared order."""
    if not isinstance(columns, dict) or not columns:
        raise ValueError(f"{label} requires an ordered object of column names and types")
    for column, dtype in columns.items():
        identifier(column)
        if not isinstance(dtype, str) or dtype not in TYPES:
            raise ValueError(f"{label}.{column}: unsupported type {dtype!r}")
    if not isinstance(key, list) or not key or not all(isinstance(c, str) and c in columns for c in key):
        raise ValueError(f"{label}: key must be a nonempty list of declared columns")
    if len(set(key)) != len(key):
        raise ValueError(f"{label}: repeated key column")


def validate_tags(tags: object) -> None:
    """Require unique, stable product-level labels."""
    if not isinstance(tags, list) or not all(
        isinstance(tag, str) and len(tag) <= 63 and TAG.fullmatch(tag) for tag in tags
    ):
        raise ValueError("contract.tags must be a list of lowercase tags of at most 63 characters")
    if len(set(tags)) != len(tags):
        raise ValueError("contract.tags must not contain duplicates")


def validate_governance(governance):
    """Validate the product's accountable team and operational priority."""
    mapping(governance, ["owner", "criticality"], "governance")
    owner = governance["owner"]
    if not isinstance(owner, str) or not owner.strip() or owner != owner.strip() or len(owner) > 128:
        raise ValueError("governance.owner must be nonempty text of at most 128 characters")
    if governance["criticality"] not in ("P1", "P2", "P3", "P4"):
        raise ValueError("governance.criticality must be P1, P2, P3, or P4")


def column_pii(annotation):
    """Resolve a validated annotation, treating absent evidence as unclassified."""
    return annotation.get("pii", PII_BASIS.get(annotation.get("pii_basis"), "unclassified"))


def pipeline_tags(contract):
    """Summarize contract tags and classify declared input and refined columns."""
    classifications = {
        column_pii(scope.get("column_metadata", {}).get(column, {}))
        for scope in (contract, contract["output"])
        for column in scope["columns"]
    }
    governance = contract.get("governance", {})
    return {
        "tags": contract.get("tags", []),
        "owner": governance.get("owner"),
        "criticality": governance.get("criticality"),
        "contains_pii": True if "pii" in classifications else None if "unclassified" in classifications else False,
    }


def validate_column_metadata(metadata, columns, scope):
    """Validate descriptive PII labels for declared columns without changing the schema."""
    label = f"{scope}.column_metadata"
    if not isinstance(metadata, dict):
        raise ValueError(f"{label} must be an object keyed by declared columns")
    for name, annotation in metadata.items():
        if name not in columns:
            raise ValueError(f"{label}: undeclared column {name!r}")
        try:
            mapping(annotation, ["description"], "column annotation", ["pii", "pii_basis"])
        except ValueError as exc:
            raise ValueError(f"{label}.{name}: {exc}") from exc
        if "pii" in annotation and annotation["pii"] not in ("pii", "non_pii", "unclassified"):
            raise ValueError(f"{label}.{name}.pii must be pii, non_pii, or unclassified")
        if "pii_basis" in annotation:
            basis = annotation["pii_basis"]
            if not isinstance(basis, str) or basis not in PII_BASIS:
                raise ValueError(f"{label}.{name}.pii_basis must be a supported classification basis")
            if "pii" in annotation and annotation["pii"] != PII_BASIS[basis]:
                raise ValueError(f"{label}.{name}: classification conflicts with pii_basis")
        if not isinstance(annotation["description"], str) or not annotation["description"].strip():
            raise ValueError(f"{label}.{name}.description must be nonempty text")


def cell_ok(value: object, dtype: str) -> bool:
    """Check whether a fixture value matches its declared column type."""
    if dtype == "DATE":
        try:
            return type(value) is str and date.fromisoformat(value).isoformat() == value
        except ValueError:
            return False
    if dtype == "BIGINT":
        return type(value) is int and -(2**63) <= value < 2**63
    return type(value) is (str if dtype == "VARCHAR" else bool)


def rows_ok(rows, columns, key, label):
    """Validate the shape and typed cells of each example row."""
    if not isinstance(rows, list):
        raise ValueError(f"{label}: expected a list of rows")
    for i, row in enumerate(rows):
        if not isinstance(row, list) or len(row) != len(columns):
            raise ValueError(f"{label} row {i + 1}: expected {len(columns)} cells")
        for (column, dtype), value in zip(columns.items(), row):
            if value is None and column not in key:
                continue
            if not cell_ok(value, dtype):
                raise ValueError(f"{label} row {i + 1}: {column} must be {dtype}")


def validate(c: dict[str, Any]) -> dict[str, Any]:
    """Check product meaning, source rules and examples before accepting a contract."""
    contract = c
    mapping(
        contract,
        ["version", "id", "intent", "source", "columns", "key", "output", "cases"],
        "contract",
        ["rejections", "corrections", "schedule", "sla", "tags", "column_metadata", "governance"],
    )
    if type(contract["version"]) is not int or contract["version"] != 2:
        raise ValueError("Expected contract version 2")
    identifier(contract["id"])
    if not isinstance(contract["intent"], str) or not contract["intent"].strip():
        raise ValueError("Describe the desired output in intent")

    validate_source(contract)
    validate_input(contract)
    validate_output(contract["output"])
    case_names = validate_cases(contract)
    validate_rejections(contract, case_names)
    return contract


def validate_source(contract: dict[str, Any]) -> None:
    """Check where rows come from and which source options can coexist."""
    source = contract["source"]
    mapping(source, ["kind"], "source", ["table", "product", "layer"])
    kind = source["kind"]
    if kind not in SOURCE_KINDS:
        raise ValueError("source.kind must be one of " + ", ".join(SOURCE_KINDS))
    if kind == "sqlite":
        identifier(source.get("table"))
    elif "table" in source:
        raise ValueError("source.table applies only to sqlite")
    if kind == "pipeline":
        if identifier(source.get("product")) == contract["id"]:
            raise ValueError("Product dependency cycle")
        if source.get("layer") not in ("trusted", "refined"):
            raise ValueError("Pipeline source.layer must be trusted or refined")
        if "schedule" in contract:
            raise ValueError("Pipeline sources require explicit local ingest-upstream, not a schedule")
    elif {"product", "layer"} & source.keys():
        raise ValueError("source.product and source.layer apply only to pipeline sources")


def validate_input(contract: dict[str, Any]) -> None:
    """Check source fields, ownership and rules governing delivery of a fact."""
    fields(contract["columns"], contract["key"], "input")
    if "governance" in contract:
        validate_governance(contract["governance"])
    if "tags" in contract:
        validate_tags(contract["tags"])
    if "column_metadata" in contract:
        validate_column_metadata(contract["column_metadata"], contract["columns"], "input")
    if "sla" in contract:
        validate_sla(contract["sla"])
    if "schedule" in contract:
        validate_schedule(contract["schedule"])
    if "corrections" in contract:
        validate_corrections(contract)


def validate_schedule(schedule: dict[str, Any]) -> None:
    """Require a real next interval and a recognized local time zone."""
    mapping(schedule, ["cron", "timezone"], "schedule")
    cron = schedule["cron"]
    if not isinstance(cron, str) or len(cron.split()) != 5:
        raise ValueError("schedule.cron requires a five-field cron expression")
    try:
        croniter(cron, datetime(2000, 1, 1)).get_next(datetime)
    except (ValueError, KeyError, OverflowError) as exc:
        raise ValueError(f"schedule.cron cannot produce a scheduled interval: {cron}") from exc
    try:
        ZoneInfo(schedule["timezone"])
    except (TypeError, ValueError, ZoneInfoNotFoundError) as exc:
        raise ValueError("schedule.timezone must name an IANA time zone") from exc


def validate_corrections(contract: dict[str, Any]) -> None:
    """Keep the ordering of corrections independent of the key identifying a fact."""
    policy = contract["corrections"]
    mapping(policy, ["revision", "updated_at"], "corrections")
    for column in policy.values():
        if not isinstance(column, str) or contract["columns"].get(column) != "BIGINT" or column in contract["key"]:
            raise ValueError("corrections ordering columns must be declared non-key BIGINT fields")
    if policy["revision"] == policy["updated_at"]:
        raise ValueError("corrections ordering columns must be distinct")


def validate_output(output: dict[str, Any]) -> None:
    """Check the columns and key that define one published row."""
    mapping(output, ["columns", "key"], "output", ["column_metadata"])
    fields(output["columns"], output["key"], "output")
    if "column_metadata" in output:
        validate_column_metadata(output["column_metadata"], output["columns"], "output")


def validate_cases(contract: dict[str, Any]) -> set[str]:
    """Check agreed examples and return the baselines available to rejection tests."""
    output = contract["output"]
    if not isinstance(contract["cases"], list) or not contract["cases"]:
        raise ValueError("Supply at least one independently agreed acceptance case")
    positions = [list(output["columns"]).index(k) for k in output["key"]]
    names = set()
    for case in contract["cases"]:
        mapping(case, ["name", "deliveries", "expected"], "case")
        name = case["name"]
        if not isinstance(name, str) or not name.strip() or name in names:
            raise ValueError("Cases require distinct, nonempty names")
        names.add(name)
        if not isinstance(case["deliveries"], list) or not case["deliveries"]:
            raise ValueError(f"{name}: supply at least one delivery")
        for batch in case["deliveries"]:
            rows_ok(batch, contract["columns"], contract["key"], name)
        rows_ok(case["expected"], output["columns"], output["key"], name)
        keys = [tuple(row[i] for i in positions) for row in case["expected"]]
        if len(keys) != len(set(keys)):
            raise ValueError(f"{name}: expected rows violate declared output key")
    return names


def validate_rejections(contract: dict[str, Any], case_names: set[str]) -> None:
    """Each rejection must start from an approved case and name the failing rule."""
    rejections = contract.get("rejections", [])
    if not isinstance(rejections, list):
        raise ValueError("rejections must be a list")
    names = case_names.copy()
    for fixture in rejections:
        mapping(fixture, ["name", "baseline", "delivery", "stage", "check"], "rejection")
        name = fixture["name"]
        if not isinstance(name, str) or not name.strip() or name in names:
            raise ValueError("Rejections require distinct, nonempty names")
        names.add(name)
        if not isinstance(fixture["baseline"], str) or fixture["baseline"] not in case_names:
            raise ValueError(f"{name}: baseline must name an approved case")
        if fixture["stage"] not in ("raw", "trusted", "refined"):
            raise ValueError(f"{name}: expected a raw, trusted or refined stage")
        identifier(fixture["check"])
        rows_ok(fixture["delivery"], contract["columns"], contract["key"], name)


def _unique(pairs):
    """Reject duplicate keys while constructing a JSON object."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def read_contract(path: Path) -> dict[str, Any]:
    """Read and validate a contract using its file extension."""
    path = Path(path)
    return parse_contract(path.read_text(), path.suffix)


def parse_contract(text: str, suffix: str) -> dict[str, Any]:
    """Decode the contract text with the selected metadata parser."""
    if suffix.lower() in {".yaml", ".yml"}:
        return validate(parse_yaml(text))
    return validate(json.loads(text, object_pairs_hook=_unique))


def contract_path(root: Path, name: str) -> Path:
    """Find the installed contract for a validated pipeline name."""
    return resolve_file(Path(root) / "contracts" / identifier(name) / "contract")


def load_contract(root: Path, name: str) -> dict[str, Any]:
    """Load the installed contract and verify its pipeline identity."""
    c = read_contract(contract_path(root, name))
    if c["id"] != name:
        raise ValueError(f"Contract ID does not match requested pipeline {name}")
    return c


def modules(contract: dict[str, Any]) -> dict[str, str]:
    """Map each worker-owned model to its editable SQL file."""
    name = identifier(contract["id"])
    return {f"{stage}_{name}": f"pipelines/{stage}/{name}/transform.sql" for stage in ("trusted", "refined")}


def model_inputs(contract: dict[str, Any]) -> dict[str, str]:
    """Immediate physical predecessor of every editable layer, in dependency order."""
    previous = "raw_" + identifier(contract["id"])
    result = {}
    for model in modules(contract):
        result[model] = previous
        previous = model
    return result


def validate_dependencies(root: Path, contract: dict[str, Any]) -> None:
    """Check the registered upstream chain for cycles and compatible field types and grain."""
    seen = {contract["id"]}
    current = contract
    while current["source"]["kind"] == "pipeline":
        source = current["source"]
        name = source["product"]
        if name in seen:
            raise ValueError("Product dependency cycle")
        seen.add(name)
        path = contract_path(root, name)
        if not path.is_file():
            raise ValueError(f"Upstream product is not registered: {name}")
        upstream = load_contract(root, name)
        schema = upstream if source["layer"] == "trusted" else upstream["output"]
        if any(schema["columns"].get(field) != kind for field, kind in current["columns"].items()):
            raise ValueError(f"Upstream columns or types differ from the input contract: {name}.{source['layer']}")
        if set(schema["key"]) != set(current["key"]):
            raise ValueError(f"Downstream input key must preserve upstream grain: {name}.{source['layer']}")
        current = upstream
