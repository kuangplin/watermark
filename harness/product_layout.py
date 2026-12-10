"""Version-two product bundles and their contract-derived, layer-local definitions."""
from pathlib import Path

from harness.contracts import modules, read_contract, validate
from harness.metadata import equivalent, parse_yaml, resolve_file, yaml_text


STAGES = ("raw", "trusted", "refined")


def generated_files(contract):
    """Return the factory-owned definitions. Workers author the two downstream SELECTs."""
    validate(contract)
    if contract["version"] != 2:
        raise ValueError("Layer product definitions require a version 2 contract")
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
        columns = [f'"{column}"' for column in spec["columns"]]
        fields = ",\n    ".join(f"{column} {kind} NOT NULL" for column, kind in zip(columns, spec["columns"].values()))
        files[f"{folder}/ddl.sql"] = f'CREATE TABLE IF NOT EXISTS "{table}" (\n    {fields}\n);\n'
        # Replays are valid raw history. Downstream tables must also satisfy their grain.
        nulls = " OR ".join(f"{column} IS NULL" for column in columns)
        if stage == "raw":
            checks = f'WHERE {nulls}'
            schedule = {"cron": "0 0 * * *", "timezone": "UTC"}
            selection = ",\n    ".join(columns)
            files[f"{folder}/transform.sql"] = f'SELECT\n    {selection}\nFROM "{source}";\n'
        else:
            key = ", ".join(f'"{column}"' for column in spec["key"])
            checks = f'QUALIFY {nulls}\n    OR COUNT(*) OVER (PARTITION BY {key}) > 1'
            schedule = {"upstream_dag": f"{name}_{previous}", "on": "success"}
        files[f"{folder}/checks.sql"] = f'SELECT *\nFROM "{table}"\n{checks};\n'
        files[f"{folder}/dag.py"] = (
            f'"""Airflow DAG for the {table} product."""\n'
            'from environment.product_dags import make_dag\n\n'
            f'dag = make_dag("{name}", "{stage}", {schedule!r})\n'
        )
        files[metadata] = yaml_text({
            "version": 2, "pipeline": name, "layer": stage, "relation": table, "input": source,
            "dag_id": f"{name}_{stage}", "schedule": schedule,
            "dag": "dag.py", "ddl": "ddl.sql", "transform": "transform.sql", "checks": "checks.sql",
        })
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
        if (registered != contract or
                list(registered["columns"]) != list(contract["columns"]) or
                list(registered["output"]["columns"]) != list(contract["output"]["columns"])):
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
        matches = equivalent(parse_yaml(actual), parse_yaml(content)) if path.suffix == ".yaml" else actual == content
        if not matches:
            raise ValueError(f"Product definition differs from approved contract: {relative}")
        files[relative] = actual

    for relative in modules(contract).values():
        path = workspace_file(root, relative)
        if require_models and not initialize and not path.exists():
            raise ValueError(f"Missing product transformation: {relative}")
    return files
