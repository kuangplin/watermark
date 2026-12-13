"""Rehearse a migration with the public Watermark CLI, in a private project."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import time
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

import duckdb
import yaml

from . import BASE, HERE, HOME, MODEL

Record = dict[str, Any]


def products() -> dict[str, Record]:
    """Use the same declarations for adoption, graph identity and the course."""
    data: dict[str, Record] = yaml.safe_load((MODEL / "products.yaml").read_text())
    return data


def fingerprint(paths: list[Path]) -> str:
    """Bind generated evidence to the exact source text, independent of checkout location."""
    digest = hashlib.sha256()
    for path in sorted(paths):
        digest.update(path.name.encode() + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()


def json_file(path: Path, contents: Record) -> None:
    """Replace only complete evidence, never leave a partial JSON file after interruption."""
    text = json.dumps(contents, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as handle:
        handle.write(text)
    Path(handle.name).replace(path)


def seed(root: Path) -> None:
    """Create two independent sources once. Recovery never silently overwrites a modified feed."""
    root.mkdir(parents=True, exist_ok=True)
    for name, files in [("legacy", [BASE, HERE / "legacy.sql"]), ("finance", [HERE / "finance.sql"])]:
        db = root / f"{name}.duckdb"
        marker = root / f"{name}.sha256"
        revision = fingerprint(files)
        if db.exists():
            if not marker.exists() or marker.read_text() != revision:
                raise ValueError(f"Unrecognized or older {name} database. Build in a fresh directory")
            continue
        temporary = root / f"{name}.{os.getpid()}.duckdb"
        try:
            with duckdb.connect(str(temporary)) as conn:
                for file in files:
                    conn.execute(file.read_text())
            marker.write_text(revision)
            temporary.replace(db)
        finally:
            temporary.unlink(missing_ok=True)


def framework() -> Path:
    """Resolve the checkout used for the rest of the retail exercises."""
    from Retail.tools import WM

    launcher = WM.resolve() / "watermark"
    if not launcher.is_file():
        raise ValueError("Set WATERMARK_HOME to a Watermark checkout, or run the sample without build")
    return launcher


def cli(root: Path, *args: str) -> Record:
    """Call a deterministic command. Persist commands and timing without data rows."""
    start = time.perf_counter()
    proc = subprocess.run(
        [str(framework()), *args], cwd=root, capture_output=True, text=True, timeout=180
    )
    event = dict(args=list(args), ok=proc.returncode == 0, ms=round((time.perf_counter() - start) * 1000))
    with (root / "commands.jsonl").open("a") as log:
        log.write(json.dumps(event) + "\n")
    if proc.returncode:
        raise ValueError(f"watermark {' '.join(args)} failed. {proc.stderr or proc.stdout}")
    result: Record = json.loads(proc.stdout)
    return result


def publish(root: Path = HOME) -> Record:
    """Resume an unused scaffold, but never overwrite evidence of a prior delivery."""
    seed(root)
    if not (root / "watermark.yaml").exists():
        cli(root, "init")
    profile = cli(root, "semantic", "profile", "--database", "legacy.duckdb")
    plan = products()
    if set(plan) != set(profile["tables"]):
        raise ValueError("Review the physical inventory against products.yaml")
    receipts: Record = {}
    for i, (name, product) in enumerate(plan.items(), 1):
        print(f"[{i:02d}/{len(plan)}] {name}", flush=True)
        key = product["key"]
        if key not in profile["tables"][name]["keys"]:
            raise ValueError(f"Missing key for {name}")
        if not (root / f"pipelines/{name}").exists():
            cli(
                root,
                "semantic",
                "adopt",
                name,
                "--database",
                "legacy.duckdb",
                "--table",
                name,
                "--key",
                key,
                "--owner",
                product["owner"],
                "--synthetic",
            )
            pending = True
            verified = False
        else:
            status = cli(root, "status", name)
            if status["active"] and status["changed"]:
                raise ValueError(f"Explicit review required for changed product {name}")
            pending = status["report"] is None
            # A lock or missing marker can hide an existing publication. Re-running would
            # replace its run ID and invalidate consumers before anyone reviews the incident.
            prior = status.get("generation") is not None or status.get("latest") is not None
            if status.get("report_error") or status.get("incidents") or (pending and prior):
                reason = status.get("report_error") or "Resolve the previous delivery or incident"
                raise ValueError(f"Review publication for {name}. {reason}")
            verified = status["verified"]
        # Deployment verifies its own isolated copy too. Keep a named proof in the author workspace.
        if not verified:
            revision = cli(root, "build", name)["revision"]
            proof = cli(root, "verify", name)
            if not proof["passed"] or proof["lineage"]["product_revision"] != revision:
                raise ValueError(f"Author proof does not match the reviewed revision for {name}")
        expected = cli(root, "run", name) if pending else status["report"]
        proof = cli(root, "verify", name, "--env", "local")
        # The first run supplies a release token. On a repeat, also pin the observed report run.
        if (
            proof.get("passed") is not True
            or proof.get("release_id") != expected["release_id"]
            or not proof.get("run")
            or (not pending and proof["run"] != expected["run"])
        ):
            raise ValueError(f"Verifier receipt does not match the publication for {name}")
        if proof["rows"] != profile["tables"][name]["rows"]:
            raise ValueError(f"Source and published row counts differ for {name}")
        receipts[name] = proof
    json_file(root / "discovery.json", profile)
    json_file(root / "receipts.json", receipts)
    return receipts


def compile_project(root: Path = HOME) -> Record:
    """Select a revision only after source, journal, contract and graph checks pass."""
    from shutil import copyfile

    from . import WAREHOUSE
    from .graph import compare
    from .reports import reconcile
    from .runtime import ARTIFACTS, Store, connect, hash_rows, inputs

    target = root / "semantic/meridian"
    target.mkdir(parents=True, exist_ok=True)
    for path in [*MODEL.glob("*.yaml"), *MODEL.glob("*.sql")]:
        copyfile(path, target / path.name)
    report = cli(root, "semantic", "compile", "meridian")
    folder = root / report["folder"]
    with connect(root / "legacy.duckdb") as source, connect(root / WAREHOUSE) as warehouse:
        snapshot = hash_rows(source, products(), prefix="")
        if snapshot != hash_rows(warehouse, products()):
            raise ValueError("Refined rows no longer match source records")
    pin = dict(
        **report, inputs=inputs(), artifacts=fingerprint([folder / f for f in ARTIFACTS]), rows=snapshot
    )
    candidate = Store(root, candidate=pin)
    evidence = reconcile(candidate)
    if not evidence["passed"]:
        failed = [c["name"] for c in evidence["controls"] if not c["passed"]]
        raise ValueError("Failed controls. Hold this release for review. " + ", ".join(failed))
    # Each revision owns its Ontop capture. A failed query cannot overwrite the selected trace.
    graph = compare(candidate, True)
    json_file(root / "current.json", pin)
    return dict(
        **pin, events=graph["events"], query=graph["virtual"]["id"], controls=evidence["controls"]
    )


def freeze(root: Path = HOME) -> None:
    """Export a portable, synthetic teaching sample with no live database or machine paths."""
    from shutil import copyfile

    from .graph import compare
    from .reports import pipeline, reconcile
    from .runtime import ARTIFACTS, SAMPLE, Store

    store = Store(root)
    if not store.live:
        raise ValueError("Publish first")
    if not reconcile(store)["passed"]:
        raise ValueError("Resolve the failed controls before exporting a sample")
    compare(store)
    deliveries = {name: pipeline(store, name) for name in products()}
    SAMPLE.mkdir(exist_ok=True)
    for name in ARTIFACTS:
        # RDFLib emits an extra blank line. Canonicalize only the portable text copies.
        (SAMPLE / name).write_text((store.folder / name).read_text().rstrip() + "\n")
    copyfile(root / "discovery.json", SAMPLE / "discovery.json")
    copyfile(store.trace, SAMPLE / "ontop.json")

    json_file(SAMPLE / "products.json", deliveries)
    json_file(
        SAMPLE / "current.json",
        {
            **store.pin,
            "folder": ".",
            "artifacts": fingerprint([SAMPLE / name for name in ARTIFACTS]),
            "capture": fingerprint(
                [SAMPLE / file for file in ("discovery.json", "products.json", "ontop.json")]
            ),
        },
    )
