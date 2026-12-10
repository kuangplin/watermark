"""Layer-first workspace artifacts derived from one approved pipeline contract."""
import json
from pathlib import Path

from harness.contracts import contract_path, modules, validate
from harness.metadata import equivalent, parse_yaml, resolve_file, yaml_text

# The archived path is part of the content-addressed legacy release format.
DAG = "environment/dags/pipeline_delivery.py"
LEGACY_DAG_SOURCE = "environment/legacy_delivery.py"


def layout(contract, contract_ext=".yaml"):
    validate(contract)
    name = contract["id"]
    return {
        "version": 1, "pipeline": name, "contract": f"contracts/{name}/contract{contract_ext}",
        "scheduler": {"dag": DAG, "activation": "verified release binding"},
        "raw_ddl": f"pipelines/ddl/{name}.sql",
        "transforms": modules(contract),
        "publication_check": f"pipelines/checks/{name}.sql",
        "acceptance_cases": [case["name"] for case in contract["cases"]],
    }


def artifacts(contract, contract_ext=".yaml", manifest_ext=".yaml"):
    spec = layout(contract, contract_ext)
    name = spec["pipeline"]
    fields = ",\n    ".join(f'"{key}" {kind} NOT NULL' for key, kind in contract["columns"].items())
    grain = ", ".join(f'"{key}"' for key in contract["output"]["key"])
    return {
        spec["raw_ddl"]: f'CREATE TABLE IF NOT EXISTS "raw_{name}" (\n    {fields}\n);\n',
        spec["publication_check"]: (f'SELECT {grain}\nFROM "published_{name}"\n'
                                    f'GROUP BY {grain}\nHAVING COUNT(*) > 1;\n'),
        f"pipelines/manifests/{name}{manifest_ext}": (json.dumps(spec, indent=2) + "\n"
                                                   if manifest_ext == ".json" else yaml_text(spec)),
    }


def read_artifacts(root, contract, *, initialize=False):
    """Old, model-only workspaces use the identical contract-derived definitions in memory."""
    root = Path(root).resolve()
    name = contract["id"]
    manifest = resolve_file(root / "pipelines/manifests" / name)
    contract_file = contract_path(root, name)
    contract_ext = contract_file.suffix
    if not contract_file.exists() and manifest.suffix == ".json":
        contract_ext = ".json"  # Version-two examples stored the contract beside their input.
    expected = artifacts(contract, contract_ext, manifest.suffix)
    present = {}
    for name, content in expected.items():
        path = root / name
        if path.resolve() != path:
            raise ValueError(f"Unexpected symlink in pipeline layout: {name}")
        if path.exists():
            actual = path.read_text()
            matches = (equivalent(parse_yaml(actual), parse_yaml(content)) if path.suffix in {".yaml", ".yml"}
                       else actual == content)
            if not matches:
                raise ValueError(f"Pipeline artifact differs from the approved contract: {name}")
            present[name] = content
    if present and present.keys() != expected.keys() and not initialize:
        missing = sorted(expected.keys() - present.keys())
        raise ValueError(f"Incomplete pipeline manifest bundle: {', '.join(missing)}")
    return expected
