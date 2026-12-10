"""Approved pipeline contracts and their versioned SQL module paths."""

import json
import re
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from croniter import croniter

from harness.metadata import parse_yaml, resolve_file

IDENTIFIER = re.compile(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)*\Z")
TAG = re.compile(r"[a-z][a-z0-9]*(?:[-_][a-z0-9]+)*\Z")
TYPES = {"VARCHAR", "BIGINT", "DATE", "BOOLEAN"}


def identifier(value):
    """Validate an identifier before using it in paths or SQL."""
    if not isinstance(value, str) or len(value) > 63 or not IDENTIFIER.fullmatch(value):
        raise ValueError(f"Expected a lowercase SQL identifier, got {value!r}")
    return value


def mapping(value, required, label, optional=()):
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


def fields(columns, key, label):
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


def validate_tags(tags):
    """Require unique, stable product-level labels."""
    if not isinstance(tags, list) or not all(
        isinstance(tag, str) and len(tag) <= 63 and TAG.fullmatch(tag) for tag in tags
    ):
        raise ValueError("contract.tags must be a list of lowercase tags of at most 63 characters")
    if len(set(tags)) != len(tags):
        raise ValueError("contract.tags must not contain duplicates")


def validate_column_metadata(metadata, columns, scope):
    """Validate descriptive PII labels for declared columns without changing the schema."""
    label = f"{scope}.column_metadata"
    if not isinstance(metadata, dict):
        raise ValueError(f"{label} must be an object keyed by declared columns")
    for name, annotation in metadata.items():
        if name not in columns:
            raise ValueError(f"{label}: undeclared column {name!r}")
        try:
            mapping(annotation, ["pii", "description"], "column annotation")
        except ValueError as exc:
            raise ValueError(f"{label}.{name}: {exc}") from exc
        if annotation["pii"] not in ("pii", "non_pii", "unclassified"):
            raise ValueError(f"{label}.{name}.pii must be pii, non_pii, or unclassified")
        if not isinstance(annotation["description"], str) or not annotation["description"].strip():
            raise ValueError(f"{label}.{name}.description must be nonempty text")


def cell_ok(value, dtype):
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


def validate(c):
    """Check product meaning, source rules and examples before accepting a contract."""
    mapping(
        c,
        ["version", "id", "intent", "source", "columns", "key", "output", "cases"],
        "contract",
        ["rejections", "corrections", "schedule", "sla", "tags", "column_metadata"],
    )
    if type(c["version"]) is not int or c["version"] != 2:
        raise ValueError("Expected contract version 2")
    identifier(c["id"])
    if not isinstance(c["intent"], str) or not c["intent"].strip():
        raise ValueError("Describe the desired output in intent")
    mapping(c["source"], ["kind"], "source", ["table"])
    kind = c["source"]["kind"]
    if kind not in ("csv", "sqlite", "pubsub"):
        raise ValueError("source.kind must be csv, sqlite, or pubsub")
    if kind == "sqlite":
        identifier(c["source"].get("table"))
    elif "table" in c["source"]:
        raise ValueError("source.table applies only to sqlite")
    fields(c["columns"], c["key"], "input")
    if "tags" in c:
        validate_tags(c["tags"])
    if "column_metadata" in c:
        validate_column_metadata(c["column_metadata"], c["columns"], "input")
    if "sla" in c:
        validate_sla(c["sla"])
    if "schedule" in c:
        schedule = c["schedule"]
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
    if "corrections" in c:
        policy = c["corrections"]
        mapping(policy, ["revision", "updated_at"], "corrections")
        for column in policy.values():
            if not isinstance(column, str) or c["columns"].get(column) != "BIGINT" or column in c["key"]:
                raise ValueError("corrections ordering columns must be declared non-key BIGINT fields")
        if policy["revision"] == policy["updated_at"]:
            raise ValueError("corrections ordering columns must be distinct")
    output = c["output"]
    mapping(output, ["columns", "key"], "output", ["column_metadata"])
    fields(output["columns"], output["key"], "output")
    if "column_metadata" in output:
        validate_column_metadata(output["column_metadata"], output["columns"], "output")
    if not isinstance(c["cases"], list) or not c["cases"]:
        raise ValueError("Supply at least one independently agreed acceptance case")
    names = set()
    for case in c["cases"]:
        mapping(case, ["name", "deliveries", "expected"], "case")
        name = case["name"]
        if not isinstance(name, str) or not name.strip() or name in names:
            raise ValueError("Cases require distinct, nonempty names")
        names.add(name)
        if not isinstance(case["deliveries"], list) or not case["deliveries"]:
            raise ValueError(f"{name}: supply at least one delivery")
        for batch in case["deliveries"]:
            rows_ok(batch, c["columns"], c["key"], name)
        rows_ok(case["expected"], output["columns"], output["key"], name)
        positions = [list(output["columns"]).index(k) for k in output["key"]]
        keys = [tuple(row[i] for i in positions) for row in case["expected"]]
        if len(keys) != len(set(keys)):
            raise ValueError(f"{name}: expected rows violate declared output key")
    rejections = c.get("rejections", [])
    if not isinstance(rejections, list):
        raise ValueError("rejections must be a list")
    case_names = names.copy()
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
        rows_ok(fixture["delivery"], c["columns"], c["key"], name)
    return c


def _unique(pairs):
    """Reject duplicate keys while constructing a JSON object."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def read_contract(path):
    """Read and validate a contract using its file extension."""
    path = Path(path)
    return parse_contract(path.read_text(), path.suffix)


def parse_contract(text, suffix):
    """Decode the contract text with the selected metadata parser."""
    if suffix.lower() in {".yaml", ".yml"}:
        return validate(parse_yaml(text))
    return validate(json.loads(text, object_pairs_hook=_unique))


def contract_path(root, name):
    """Find the installed contract for a validated pipeline name."""
    return resolve_file(Path(root) / "contracts" / identifier(name) / "contract")


def load_contract(root, name):
    """Load the installed contract and verify its pipeline identity."""
    c = read_contract(contract_path(root, name))
    if c["id"] != name:
        raise ValueError(f"Contract ID does not match requested pipeline {name}")
    return c


def modules(contract):
    """Map each worker-owned model to its editable SQL file."""
    name = identifier(contract["id"])
    return {f"{stage}_{name}": f"pipelines/{stage}/{name}/transform.sql" for stage in ("trusted", "refined")}


def model_inputs(contract):
    """Immediate physical predecessor of every editable layer, in dependency order."""
    previous = "raw_" + identifier(contract["id"])
    result = {}
    for model in modules(contract):
        result[model] = previous
        previous = model
    return result
