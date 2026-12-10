"""Prepare the optional equipment workspace and activate its verified scheduled release."""
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from cli import register
from harness.contracts import modules, read_contract
from harness.layout import LEGACY_DAG_SOURCE
from harness.metadata import resolve_file
from controller.jobs import atomic
from environment.release import CATALOG, ROOT, capture, digest, install_product_dags, materialize, product_paths, publish


def example_contract(example):
    """Resolve the single registered product, or the standalone legacy fixture."""
    folder = example / "contracts"
    if not folder.is_dir():
        return resolve_file(example / "contract")
    products = [path for path in folder.iterdir() if path.is_dir()]
    if len(products) != 1:
        raise ValueError("The scheduled example must contain one registered product")
    return resolve_file(products[0] / "contract")


def prepare(data, example):
    """Seed missing example files and activate the verified release, preserving workspace edits."""
    approved = example_contract(example)
    manifest, source = capture(approved, example, example / "input.csv")
    package = json.loads(manifest)
    name = package["pipeline"]
    workspace = data / "workspace"
    legacy = data / "release.json"
    product = package["version"] == 4
    if product:
        existing = list((workspace / "contracts").glob("*/contract.*"))
        if (legacy.exists() or any(read_contract(path)["version"] == 1 for path in existing)
                or (not existing and (data / "warehouse.duckdb").exists())):
            (data / "products").mkdir(parents=True, exist_ok=True)
        workspace, _ = product_paths(data)
    if legacy.exists() and not product:
        # Upgrade the original demo only if its recorded input still matches.
        input_hash = digest(source)
        old = json.loads(legacy.read_text())
        if old != {"pipeline": name, "input": input_hash + ".csv", "sha256": input_hash}:
            raise ValueError("Existing Watermark release differs from the demo; preserve it and use a new Watermark instance")
        if digest((data / "inputs" / old["input"]).read_bytes()) != input_hash:
            raise ValueError("Existing Watermark input differs from the recorded release")

    register(workspace, name, approved)
    package_model_paths = set(modules(read_contract(approved)).values())
    for relative, content in package["files"].items():
        model = workspace / relative
        if relative in package_model_paths and not model.exists():
            model.parent.mkdir(parents=True, exist_ok=True)
            atomic(model, content)

    release_id = publish(data, name + "_raw" if product else "pipeline_delivery", manifest, source)
    print(f"Verified scheduled {name} release {release_id}.", flush=True)
    return release_id


def current_releases(data):
    """Read the verified active packages without exposing the authoring workspace to Airflow."""
    catalog = data / CATALOG
    if not catalog.exists():
        return {}
    with closing(sqlite3.connect(catalog.resolve().as_uri() + "?mode=ro", uri=True)) as con:
        rows = con.execute("SELECT a.dag, r.id, r.manifest, r.receipt FROM active a JOIN releases r ON r.id=a.release_id")
        result = {}
        for dag, release_id, manifest_bytes, receipt_text in rows:
            receipt = json.loads(receipt_text)
            if digest(manifest_bytes) != release_id or receipt.get("release_id") != release_id or not receipt.get("passed"):
                raise ValueError("Active scheduled package has no matching verification receipt")
            result[dag] = json.loads(manifest_bytes)
        return result


def bootstrap(data, example):
    """Seed the demo once and reconcile scheduler discovery against durable active releases."""
    active = current_releases(data)
    approved = read_contract(example_contract(example))
    if approved["id"] + "_raw" not in active:
        prepare(data, example)
        active = current_releases(data)
    for dag, manifest in active.items():
        if manifest["version"] == 4:
            if dag != manifest["pipeline"] + "_raw":
                raise ValueError("Active product release belongs to another DAG")
            with TemporaryDirectory() as temp:
                materialize(Path(temp) / "workspace", manifest)
            install_product_dags(data, manifest)
        elif dag == "pipeline_delivery":
            # Historical retries continue against their original bindings and warehouse.
            folder = data / "airflow-dags"
            folder.mkdir(parents=True, exist_ok=True)
            atomic(folder / "pipeline_delivery.py", (ROOT / LEGACY_DAG_SOURCE).read_text())


if __name__ == "__main__":
    bootstrap(Path(os.environ["WATERMARK_DATA"]), ROOT / "examples/golden/equipment")
