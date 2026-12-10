"""Layer-first workspace artifacts derived from one approved pipeline contract."""
import json
from pathlib import Path

from harness.contracts import modules, validate

DAG = "environment/dags/pipeline_delivery.py"


def layout(contract):
    validate(contract)
    name = contract["id"]
    return {
        "version": 1, "pipeline": name, "contract": f"contracts/{name}/contract.json",
        "scheduler": {"dag": DAG, "activation": "verified release binding"},
        "raw_ddl": f"pipelines/ddl/{name}.sql",
        "transforms": modules(contract),
        "publication_check": f"pipelines/checks/{name}.sql",
        "acceptance_cases": [case["name"] for case in contract["cases"]],
    }


def artifacts(contract):
    spec = layout(contract)
    name = spec["pipeline"]
    fields = ",\n    ".join(f'"{key}" {kind} NOT NULL' for key, kind in contract["columns"].items())
    grain = ", ".join(f'"{key}"' for key in contract["output"]["key"])
    return {
        spec["raw_ddl"]: f'CREATE TABLE IF NOT EXISTS "raw_{name}" (\n    {fields}\n);\n',
        spec["publication_check"]: (f'SELECT {grain}\nFROM "published_{name}"\n'
                                    f'GROUP BY {grain}\nHAVING COUNT(*) > 1;\n'),
        f"pipelines/manifests/{name}.json": json.dumps(spec, indent=2) + "\n",
    }


def read_artifacts(root, contract, *, initialize=False):
    """Old, model-only workspaces use the identical contract-derived definitions in memory."""
    root = Path(root).resolve()
    expected = artifacts(contract)
    present = {}
    for name, content in expected.items():
        path = root / name
        if path.resolve() != path:
            raise ValueError(f"Unexpected symlink in pipeline layout: {name}")
        if path.exists():
            if path.read_bytes() != content.encode():
                raise ValueError(f"Pipeline artifact differs from the approved contract: {name}")
            present[name] = content
    if present and present.keys() != expected.keys() and not initialize:
        missing = sorted(expected.keys() - present.keys())
        raise ValueError(f"Incomplete pipeline manifest bundle: {', '.join(missing)}")
    return expected
