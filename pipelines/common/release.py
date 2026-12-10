"""Verified artifacts and durable Airflow run bindings for the local scheduler."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import typing
from contextlib import closing
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from controller.jobs import atomic
from harness.contracts import identifier, modules, parse_contract, read_contract
from harness.metadata import parse_yaml
from pipelines.common.file_watch import FileCutoff, FilePending, observe_file, utc
from pipelines.common.product_layout import (
    STAGES,
    custom_check_paths,
    dag_source,
    generated_files,
    layer_retry,
    read_files,
    workspace_file,
)

ROOT = Path(__file__).resolve().parents[2]
CATALOG = "scheduled-releases.sqlite"


def digest(contents: bytes) -> str:
    """Fingerprint exact bytes for catalog identity and retry integrity checks."""
    return hashlib.sha256(contents).hexdigest()


def capture(contract_file: Path, model_root: Path, source: Path | None) -> tuple[bytes, bytes]:
    """Read the exact contract, queries and source that will become a release."""
    contract_text = contract_file.read_bytes().decode()
    contract = parse_contract(contract_text, contract_file.suffix)
    if contract["source"]["kind"] == "pipeline":
        raise ValueError("Pipeline inputs are not supported by scheduled release; use ingest-upstream")
    pipeline = identifier(contract["id"])
    declared = f"contracts/{pipeline}/contract.yaml"
    files = read_files(model_root, contract)
    files[declared] = (model_root / declared).read_bytes().decode()
    for model in modules(contract).values():
        files[model] = (model_root / model).read_bytes().decode()
    package = {"version": 4, "pipeline": pipeline, "files": files}
    watch = parse_yaml(files[f"pipelines/raw/{pipeline}/layer.yaml"]).get("file_watch")
    if watch:
        contents = b""
        package.update(
            input_mode="watched_file",
            input_name=pipeline + (".csv" if contract["source"]["kind"] == "csv" else ".jsonl"),
        )
    elif source is None:
        if contract["source"]["kind"] != "sqlite":
            raise ValueError("This scheduled source requires an input file")
        # The verified package pins the feed location. Raw pins each batch in the warehouse.
        contents = b""
        package.update(input_mode="sqlite_outbox", input_name=pipeline + ".sqlite")
    else:
        contents = source.read_bytes()
        package["input_name"] = source.name
    package["input_sha256"] = digest(contents)
    manifest = json.dumps(package, sort_keys=True).encode()
    return manifest, contents


def materialize(workspace: Path, manifest: dict[str, typing.Any]) -> None:
    """Only write the contract and model paths declared by the factory."""
    if manifest["version"] != 4:
        raise ValueError("Unsupported scheduled product release version")
    name = identifier(manifest["pipeline"])
    relative = f"contracts/{name}/contract.yaml"
    files = manifest["files"]
    if not isinstance(files, dict) or relative not in files or not all(isinstance(v, str) for v in files.values()):
        raise ValueError("Invalid scheduled product files")
    contract = parse_contract(files[relative], ".yaml")
    if contract["source"]["kind"] == "pipeline":
        raise ValueError("Pipeline inputs are not supported by scheduled release; use ingest-upstream")
    if contract["id"] != name:
        raise ValueError("Scheduled product contract differs from its release")
    watch = parse_yaml(files.get(f"pipelines/raw/{name}/layer.yaml", "{}")).get("file_watch")
    mode = manifest.get("input_mode")
    if mode == "watched_file" or watch:
        valid = (
            mode == "watched_file"
            and watch
            and contract["source"]["kind"] in {"csv", "pubsub"}
            and manifest["input_name"] == name + (".csv" if contract["source"]["kind"] == "csv" else ".jsonl")
        )
    elif mode is not None:
        valid = (
            mode == "sqlite_outbox"
            and contract["source"]["kind"] == "sqlite"
            and manifest["input_name"] == name + ".sqlite"
        )
    else:
        valid = True
    if not valid or mode and manifest["input_sha256"] != digest(b""):
        raise ValueError("Invalid scheduled input mode for this contract")
    expected = {relative, *modules(contract).values(), *generated_files(contract)}
    if not expected.issubset(files):
        raise ValueError("Missing scheduled product file paths")
    expected.update(custom_check_paths(contract, files))
    if set(files) != expected:
        raise ValueError("Invalid scheduled product file paths")
    workspace = Path(workspace).absolute()
    if workspace.is_symlink():
        raise ValueError("Unexpected symlink at scheduled workspace")
    workspace = workspace.resolve()
    targets = {model: workspace_file(workspace, model) for model in files}
    for parent in {ancestor for path in targets.values() for ancestor in path.parents}:
        if parent.exists() and not parent.is_dir():
            raise ValueError(f"Invalid scheduled workspace directory: {parent}")
    # Validate the whole package in isolation before touching the destination.
    with TemporaryDirectory() as temp:
        candidate = Path(temp)
        for model, content in files.items():
            path = candidate / model
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content.encode())
        read_files(candidate, contract)
    for model, path in targets.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic(path, files[model])


def pipe(workspace: Path, *args: str) -> dict[str, typing.Any]:
    """Use the same CLI as interactive runs, with private locks for this snapshot."""
    result = subprocess.run(
        [sys.executable, str(ROOT / "cli.py"), "--workspace", str(workspace), *args],
        env={**os.environ, "PIPE_STATE_DIR": str(workspace.parent / "state")},
        capture_output=True,
        text=True,
    )
    if result.returncode:
        raise ValueError(f"Pipeline {args[0]} failed: {result.stdout.strip()} {result.stderr.strip()}")
    return json.loads(result.stdout)


def publish(data: Path, dag: str, manifest_bytes: bytes, source_bytes: bytes) -> str:
    """Verify before atomically registering and activating this content-addressed release."""
    manifest = json.loads(manifest_bytes)
    if manifest["version"] != 4:
        raise ValueError("Unsupported scheduled product release version")
    if dag != identifier(manifest["pipeline"]) + "_raw":
        raise ValueError("Scheduled DAG differs from the product raw DAG")
    input_hash = digest(source_bytes)
    if manifest["input_name"] in ("", ".", "..") or Path(manifest["input_name"]).name != manifest["input_name"]:
        raise ValueError("Invalid scheduled input name")
    if manifest["input_sha256"] != input_hash:
        raise ValueError("Scheduled input differs from release manifest")
    release_id = digest(manifest_bytes)
    with TemporaryDirectory() as temp:
        work = Path(temp) / "workspace"
        materialize(work, manifest)
        receipt = pipe(work, "verify", manifest["pipeline"], "--seed", "42")
    if not receipt["passed"]:
        raise ValueError("Scheduled release has no passing verification")
    receipt.pop("journal", None)  # The verifier's per-attempt journal is temporary.
    receipt.update(release_id=release_id, input_sha256=input_hash)
    data.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(data / CATALOG, timeout=30)) as con, con:
        con.execute("PRAGMA foreign_keys=ON")
        con.executescript("""
            CREATE TABLE IF NOT EXISTS releases (
                id TEXT PRIMARY KEY, manifest BLOB NOT NULL, input BLOB NOT NULL,
                input_sha256 TEXT NOT NULL, receipt TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS active (
                dag TEXT PRIMARY KEY, release_id TEXT NOT NULL REFERENCES releases(id));
            CREATE TABLE IF NOT EXISTS assignments (
                dag TEXT NOT NULL, run TEXT NOT NULL, release_id TEXT NOT NULL REFERENCES releases(id),
                input_sha256 TEXT NOT NULL, PRIMARY KEY (dag,run));
            CREATE TRIGGER IF NOT EXISTS releases_immutable BEFORE UPDATE ON releases
                BEGIN SELECT RAISE(ABORT,'Verified release is immutable'); END;
            CREATE TRIGGER IF NOT EXISTS releases_retained BEFORE DELETE ON releases
                BEGIN SELECT RAISE(ABORT,'Verified release is immutable'); END;
            CREATE TRIGGER IF NOT EXISTS bindings_immutable BEFORE UPDATE ON assignments
                BEGIN SELECT RAISE(ABORT,'Run binding is immutable'); END;
            CREATE TRIGGER IF NOT EXISTS bindings_retained BEFORE DELETE ON assignments
                BEGIN SELECT RAISE(ABORT,'Run binding is immutable'); END;
        """)
        con.execute(
            "INSERT INTO releases VALUES (?,?,?,?,?) ON CONFLICT(id) DO NOTHING",
            (release_id, manifest_bytes, source_bytes, input_hash, json.dumps(receipt)),
        )
        stored = con.execute("SELECT manifest,input,input_sha256 FROM releases WHERE id=?", (release_id,)).fetchone()
        if stored != (manifest_bytes, source_bytes, input_hash):
            raise ValueError("Stored scheduled release differs from its verified artifacts")
        con.execute(
            """INSERT INTO active VALUES (?,?) ON CONFLICT(dag)
                       DO UPDATE SET release_id=excluded.release_id""",
            (dag, release_id),
        )
    install_product_dags(data, manifest)
    return release_id


def install_product_dags(data: Path, manifest: dict[str, typing.Any]) -> None:
    """Expose only factory-owned, verified entry points to the Airflow DAG processor."""
    name = identifier(manifest["pipeline"])
    for stage in STAGES:
        relative = f"pipelines/{stage}/{name}/dag.py"
        target = data / "airflow-dags" / f"{name}_{stage}.py"
        target.parent.mkdir(parents=True, exist_ok=True)
        content = manifest["files"][relative].replace(
            "from environment.product_dags import make_dag",
            "from pipelines.common.product_dags import make_dag",
        )
        original = manifest["files"][relative]
        if original != content:
            authored = workspace_file(product_paths(data)[0].resolve(), relative)
            if authored.is_file() and authored.read_text() == original:
                atomic(authored, content)
        metadata = parse_yaml(manifest["files"][f"pipelines/{stage}/{name}/layer.yaml"])
        retry = layer_retry(metadata)
        watch = metadata.get("file_watch")
        if retry or watch:
            content = dag_source(name, stage, metadata["schedule"], retry, watch)
        if not target.exists() or target.read_text() != content:
            atomic(target, content)


def current_releases(
    data: Path, *, on_invalid: typing.Callable[[str, Exception], None] | None = None
) -> dict[str, dict[str, typing.Any]]:
    """Read the verified active packages without exposing the authoring workspace to Airflow."""
    catalog = data / CATALOG
    if not catalog.exists():
        return {}
    with closing(sqlite3.connect(catalog.resolve().as_uri() + "?mode=ro", uri=True)) as con:
        rows = con.execute(
            "SELECT a.dag, r.id, r.manifest, r.receipt FROM active a JOIN releases r ON r.id=a.release_id"
        )
        result = {}
        for dag, release_id, manifest_bytes, receipt_text in rows:
            try:
                receipt = json.loads(receipt_text)
                if (
                    digest(manifest_bytes) != release_id
                    or receipt.get("release_id") != release_id
                    or not receipt.get("passed")
                ):
                    raise ValueError("Active scheduled package has no matching verification receipt")
                result[dag] = json.loads(manifest_bytes)
            except (ValueError, TypeError, AttributeError) as exc:
                if on_invalid is None:
                    raise
                on_invalid(dag, exc)
        return result


def restore(data: Path, active: dict[str, dict[str, typing.Any]]) -> None:
    """Restore verified product DAGs and discard orphaned entries in the generated directory."""
    expected: set[str] = set()
    for dag, manifest in active.items():
        if manifest["version"] != 4:
            continue
        if dag != manifest["pipeline"] + "_raw":
            raise ValueError("Active product release belongs to another DAG")
        with TemporaryDirectory() as temp:
            materialize(Path(temp) / "workspace", manifest)
        install_product_dags(data, manifest)
        expected.update(f"{manifest['pipeline']}_{stage}.py" for stage in STAGES)
    for entry in (data / "airflow-dags").glob("*.py"):
        if entry.name not in expected:
            entry.unlink()


def bound_release(
    data: Path, dag: str, run: str, attempt: int, *, bind: bool = True
) -> tuple[dict[str, typing.Any], str, bytes]:
    """Read an immutable run binding, optionally creating it on the first raw attempt."""
    if not dag.endswith("_raw"):
        raise ValueError("Scheduled release bindings belong to product raw DAGs")
    name = identifier(dag[:-4])
    if attempt < 1:
        raise ValueError("Invalid Airflow task attempt")
    with closing(sqlite3.connect((data / CATALOG).as_uri() + "?mode=rw", uri=True, timeout=30)) as con:
        with con:
            con.execute(
                """INSERT INTO assignments (dag,run,release_id,input_sha256)
                           SELECT a.dag,?,r.id,r.input_sha256 FROM active a JOIN releases r ON r.id=a.release_id
                           WHERE a.dag=? AND ?=1 ON CONFLICT(dag,run) DO NOTHING""",
                (run, dag, attempt if bind else 0),
            )
            row = con.execute(
                """SELECT a.release_id,a.input_sha256,r.manifest,r.input FROM assignments a
                                 JOIN releases r ON r.id=a.release_id WHERE a.dag=? AND a.run=?""",
                (dag, run),
            ).fetchone()
    if row is None:
        raise ValueError(
            f"No verified release binding for {dag}/{run} on attempt {attempt}. "
            "Start a new DAG run if the first attempt predates release pinning."
        )
    release_id, input_hash, manifest_bytes, source_bytes = row
    if digest(manifest_bytes) != release_id or digest(source_bytes) != input_hash:
        raise ValueError("Scheduled release integrity check failed")
    manifest = json.loads(manifest_bytes)
    if manifest["version"] != 4 or manifest["pipeline"] != name:
        raise ValueError("Scheduled product binding belongs to another contract or release format")
    if manifest["input_sha256"] != input_hash or Path(manifest["input_name"]).name != manifest["input_name"]:
        raise ValueError("Invalid scheduled input manifest")
    return manifest, release_id, source_bytes


def product_paths(data: Path) -> tuple[Path, Path]:
    """Locate the installed products and their local analytical database."""
    data = data / "products"
    return data / "workspace", data / "warehouse.duckdb"


def product_token(raw_dag: str, raw_run: str, release_id: str) -> dict[str, str]:
    """Correlate the three DAG runs using an immutable assignment and unique delivery ID."""
    delivery = digest(f"{raw_dag}\0{raw_run}".encode())
    return {"raw_run": raw_run, "delivery": delivery, "release_id": release_id}


def run_interval(data: Path, dag: str, run: str, proposed: str | datetime | None = None) -> str | None:
    """Bind the scheduler interval to the raw run and recover it for downstream tasks."""
    with closing(sqlite3.connect(data / CATALOG, timeout=30)) as con, con:
        con.execute("""CREATE TABLE IF NOT EXISTS run_intervals(
            dag TEXT,run TEXT,interval_end TEXT NOT NULL,PRIMARY KEY(dag,run))""")
        if proposed is not None:
            proposed = utc(proposed).isoformat()
            con.execute(
                "INSERT OR IGNORE INTO run_intervals VALUES(?,?,?)",
                (dag, run, proposed),
            )
        row = con.execute("SELECT interval_end FROM run_intervals WHERE dag=? AND run=?", (dag, run)).fetchone()
        if proposed is not None and (row is None or row[0] != proposed):
            raise ValueError("Scheduled interval differs from original raw run")
        return row[0] if row else None


def run_product(
    data: Path,
    name: str,
    stage: str,
    run: str,
    attempt: int,
    upstream: dict[str, typing.Any] | None = None,
    *,
    interval_end: str | datetime | None = None,
) -> dict[str, typing.Any]:
    """Reopen the raw run's verified package and execute precisely one product transaction."""
    from pipelines.common.product_runtime import run_stage

    raw_dag = identifier(name) + "_raw"
    if stage not in STAGES:
        raise ValueError(f"Unknown product stage {stage}")
    if stage == "raw":
        raw_run = run
    elif isinstance(upstream, dict) and isinstance(upstream.get("raw_run"), str):
        raw_run = upstream["raw_run"]
    else:
        raise ValueError("Product stage requires the upstream raw run binding")
    manifest, release_id, source_bytes = bound_release(data, raw_dag, raw_run, attempt, bind=stage == "raw")
    interval = run_interval(data, raw_dag, raw_run, interval_end if stage == "raw" else None)
    token = product_token(raw_dag, raw_run, release_id)
    if interval:
        token["interval_end"] = interval
    if stage != "raw" and (upstream != token or run != "watermark__" + token["delivery"]):
        raise ValueError("Triggered product run differs from the upstream delivery binding")
    if stage == "raw" and manifest.get("input_mode") == "watched_file":
        if not interval:
            raise ValueError("Watched inputs require a scheduled interval end")
        watch = parse_yaml(manifest["files"][f"pipelines/raw/{name}/layer.yaml"])["file_watch"]
        captured = observe_file(data, name, interval, watch)
        if captured is None:
            raise FilePending()
        source_bytes = captured
    with TemporaryDirectory() as temp:
        workspace = Path(temp) / "workspace"
        materialize(workspace, manifest)
        contract = read_contract(workspace / "contracts" / name / "contract.yaml")
        _, database = product_paths(data)
        database.parent.mkdir(parents=True, exist_ok=True)
        airflow = dict(dag_id=f"{name}_{stage}", run_id=run, task_id=stage, try_number=attempt)
        if stage == "raw" and manifest.get("input_mode") == "sqlite_outbox":
            from pipelines.common.incremental import run_incremental_raw

            source = data / "sources" / manifest["input_name"]
            receipt = run_incremental_raw(
                workspace,
                contract,
                database,
                token["delivery"],
                release_id,
                source,
                airflow=airflow,
            )
        else:
            source = None
            if stage == "raw":
                source = Path(temp) / "input" / manifest["input_name"]
                source.parent.mkdir()
                source.write_bytes(source_bytes)
            receipt = run_stage(
                workspace,
                contract,
                database,
                stage,
                token["delivery"],
                release_id,
                source=source,
                airflow=airflow,
            )
    if interval:
        from pipelines.common.completion import mark_complete

        # Pre-upgrade receipts have no commit clock. Their first replay supplies the observation.
        committed = receipt.get("committed_at")
        mark_complete(data, name, utc(interval), stage, now=utc(committed) if committed else None)
    return token


if __name__ == "__main__":
    data = Path(os.environ["WATERMARK_DATA"])
    if len(sys.argv) not in (7, 8) or sys.argv[1] != "product":
        sys.exit("Expected product NAME STAGE RUN ATTEMPT UPSTREAM")
    _, _, name, stage, run, attempt, conf = sys.argv[:7]
    try:
        result = run_product(
            data,
            name,
            stage,
            run,
            int(attempt),
            json.loads(conf),
            interval_end=sys.argv[7] if len(sys.argv) == 8 else None,
        )
    except FilePending:
        result = {"file_pending": True}
    except FileCutoff as exc:
        result = {"file_cutoff": str(exc)}
    print(json.dumps(result), flush=True)
