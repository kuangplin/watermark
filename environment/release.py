"""Verified artifacts and durable Airflow run bindings for the local scheduler."""
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from harness.layout import DAG, LEGACY_DAG_SOURCE, artifacts, read_artifacts
from harness.contracts import identifier, modules, parse_contract, read_contract
from controller.jobs import atomic
from harness.metadata import yaml_text


ROOT = Path(__file__).resolve().parents[1]
CATALOG = "scheduled-releases.sqlite"
STAGES = ("raw", "trusted", "refined")


def digest(contents):
    """Fingerprint exact bytes for catalog identity and retry integrity checks."""
    return hashlib.sha256(contents).hexdigest()


def capture(contract_file, model_root, source):
    """Read the exact contract, queries and source that will become a release."""
    contract_text = contract_file.read_bytes().decode()
    contract = parse_contract(contract_text, contract_file.suffix)
    pipeline = identifier(contract["id"])
    files = {f"contracts/{pipeline}/contract.yaml": yaml_text(contract)}
    product = contract["version"] == 2
    if product:
        from harness.product_layout import read_files
        files.update(read_files(model_root, contract))
        declared = f"contracts/{pipeline}/contract.yaml"
        files[declared] = (model_root / declared).read_bytes().decode()
    else:
        read_artifacts(model_root, contract)
        files.update(artifacts(contract))
        files[DAG] = (ROOT / LEGACY_DAG_SOURCE).read_text()
    for model in modules(contract).values():
        files[model] = (model_root / model).read_bytes().decode()
    contents = source.read_bytes()
    manifest = json.dumps({"version": 4 if product else 3, "pipeline": pipeline, "files": files,
                           "input_sha256": digest(contents), "input_name": source.name},
                          sort_keys=True).encode()
    return manifest, contents


def materialize(workspace, manifest):
    """Only write the contract and model paths declared by the factory."""
    name = manifest["pipeline"]
    version = manifest["version"]
    extension = ".yaml" if version in (3, 4) else ".json"
    contract_file = workspace / "contracts" / identifier(name) / ("contract" + extension)
    files = manifest["files"]
    relative = str(contract_file.relative_to(workspace))
    contract = parse_contract(files[relative], extension)
    if (contract["version"] == 2) != (version == 4):
        raise ValueError("Scheduled release version and contract version disagree")
    if version == 4:
        from harness.product_layout import generated_files
        support = generated_files(contract)
    else:
        support = artifacts(contract, extension, extension)
    expected = {relative, *modules(contract).values()}
    if version in (2, 3, 4):
        expected.update(support)
        if version != 4:
            expected.add(DAG)
        if version != 4 and any(files.get(path) != content for path, content in support.items()):
            raise ValueError("Scheduled manifest, DDL or quality check differs from the contract")
    elif version != 1:
        raise ValueError("Unsupported scheduled release version")
    if contract["id"] != name or set(files) != expected:
        raise ValueError("Invalid scheduled model paths or contract")
    contract_file.parent.mkdir(parents=True)
    contract_file.write_bytes(files[relative].encode())
    for model in (*modules(contract).values(), *support):
        path = workspace / model
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((support[model] if version == 1 and model in support else files[model]).encode())
    if version == 4:
        from harness.product_layout import read_files
        read_files(workspace, contract)


def pipe(workspace, *args):
    """Use the same CLI as interactive runs, with private locks for this snapshot."""
    result = subprocess.run([sys.executable, str(ROOT / "cli.py"), "--workspace", str(workspace), *args],
                            env={**os.environ, "PIPE_STATE_DIR": str(workspace.parent / "state")},
                            capture_output=True, text=True)
    if result.returncode:
        raise ValueError(f"Pipeline {args[0]} failed: {result.stdout.strip()} {result.stderr.strip()}")
    return json.loads(result.stdout)


def publish(data, dag, manifest_bytes, source_bytes):
    """Verify before atomically registering and activating this content-addressed release."""
    manifest = json.loads(manifest_bytes)
    if manifest["version"] in (2, 3) and (dag != Path(DAG).stem or manifest["files"].get(DAG) != (ROOT / LEGACY_DAG_SOURCE).read_text()):
        raise ValueError("Scheduled DAG differs from the release binding")
    if manifest["version"] == 4 and dag != identifier(manifest["pipeline"]) + "_raw":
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
        con.execute("INSERT INTO releases VALUES (?,?,?,?,?) ON CONFLICT(id) DO NOTHING",
                    (release_id, manifest_bytes, source_bytes, input_hash, json.dumps(receipt)))
        stored = con.execute("SELECT manifest,input,input_sha256 FROM releases WHERE id=?", (release_id,)).fetchone()
        if stored != (manifest_bytes, source_bytes, input_hash):
            raise ValueError("Stored scheduled release differs from its verified artifacts")
        con.execute("""INSERT INTO active VALUES (?,?) ON CONFLICT(dag)
                       DO UPDATE SET release_id=excluded.release_id""", (dag, release_id))
    if manifest["version"] == 4:
        install_product_dags(data, manifest)
    return release_id


def install_product_dags(data, manifest):
    """Expose only factory-owned, verified entry points to the Airflow DAG processor."""
    name = identifier(manifest["pipeline"])
    for stage in STAGES:
        relative = f"pipelines/{stage}/{name}/dag.py"
        target = data / "airflow-dags" / f"{name}_{stage}.py"
        target.parent.mkdir(parents=True, exist_ok=True)
        content = manifest["files"][relative]
        if not target.exists() or target.read_text() != content:
            atomic(target, content)


def bound_release(data, dag, run, attempt, *, bind=True):
    """Read an immutable run binding, optionally creating it on the first raw attempt."""
    if attempt < 1:
        raise ValueError("Invalid Airflow task attempt")
    with closing(sqlite3.connect((data / CATALOG).as_uri() + "?mode=rw", uri=True, timeout=30)) as con:
        with con:
            con.execute("""INSERT INTO assignments (dag,run,release_id,input_sha256)
                           SELECT a.dag,?,r.id,r.input_sha256 FROM active a JOIN releases r ON r.id=a.release_id
                           WHERE a.dag=? AND ?=1 ON CONFLICT(dag,run) DO NOTHING""", (run, dag, attempt if bind else 0))
            row = con.execute("""SELECT a.release_id,a.input_sha256,r.manifest,r.input FROM assignments a
                                 JOIN releases r ON r.id=a.release_id WHERE a.dag=? AND a.run=?""",
                              (dag, run)).fetchone()
    if row is None:
        if dag == "pipeline_delivery" and not bind:
            raise ValueError("pipeline_delivery is deprecated. Start new deliveries with the product raw DAG.")
        raise ValueError(f"No verified release binding for {dag}/{run} on attempt {attempt}. "
                         "Start a new DAG run if the first attempt predates release pinning.")
    release_id, input_hash, manifest_bytes, source_bytes = row
    if digest(manifest_bytes) != release_id or digest(source_bytes) != input_hash:
        raise ValueError("Scheduled release integrity check failed")
    manifest = json.loads(manifest_bytes)
    if manifest["input_sha256"] != input_hash or Path(manifest["input_name"]).name != manifest["input_name"]:
        raise ValueError("Invalid scheduled input manifest")
    return manifest, release_id, source_bytes


def deliver(data, dag, run, attempt):
    """Retry a legacy single-DAG run using its original verified input and database."""
    migrated = (data / "products").is_dir() or bool(os.environ.get("WATERMARK_PRODUCT_SCHEDULER"))
    manifest, release_id, source_bytes = bound_release(data, dag, run, attempt, bind=not migrated)
    if manifest["version"] == 4:
        raise ValueError("A product release requires a stage task")
    with TemporaryDirectory() as temp:
        workspace = Path(temp) / "workspace"
        materialize(workspace, manifest)
        source = Path(temp) / "input" / manifest["input_name"]
        source.parent.mkdir()
        source.write_bytes(source_bytes)
        result = pipe(workspace, "ingest", manifest["pipeline"], str(source), str(data / "warehouse.duckdb"))
    return {**result, "release_id": release_id, "input_sha256": manifest["input_sha256"]}


def product_paths(data):
    """Keep upgraded V1 workspaces and databases accessible at their original locations."""
    if (data / "products").is_dir():
        data = data / "products"
    return data / "workspace", data / "warehouse.duckdb"


def product_token(raw_dag, raw_run, release_id):
    """Correlate the three DAG runs using an immutable assignment and unique delivery ID."""
    delivery = digest(f"{raw_dag}\0{raw_run}".encode())
    return {"raw_run": raw_run, "delivery": delivery, "release_id": release_id}


def run_product(data, name, stage, run, attempt, upstream=None):
    """Reopen the raw run's verified package and execute precisely one product transaction."""
    from harness.product_runtime import run_stage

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
    token = product_token(raw_dag, raw_run, release_id)
    if stage != "raw" and (upstream != token or run != "watermark__" + token["delivery"]):
        raise ValueError("Triggered product run differs from the upstream delivery binding")
    if manifest["version"] != 4 or manifest["pipeline"] != name:
        raise ValueError("Scheduled product binding belongs to another contract or release format")
    with TemporaryDirectory() as temp:
        workspace = Path(temp) / "workspace"
        materialize(workspace, manifest)
        contract = read_contract(workspace / "contracts" / name / "contract.yaml")
        source = None
        if stage == "raw":
            source = Path(temp) / "input" / manifest["input_name"]
            source.parent.mkdir()
            source.write_bytes(source_bytes)
        _, database = product_paths(data)
        run_stage(workspace, contract, database, stage, token["delivery"], release_id, source=source,
                  airflow=dict(dag_id=f"{name}_{stage}", run_id=run, task_id=stage, try_number=attempt))
    return token


if __name__ == "__main__":
    data = Path(os.environ["WATERMARK_DATA"])
    if sys.argv[1] == "product":
        _, _, name, stage, run, attempt, conf = sys.argv
        result = run_product(data, name, stage, run, int(attempt), json.loads(conf))
    else:
        result = deliver(data, sys.argv[1], sys.argv[2], int(sys.argv[3]))
    print(json.dumps(result), flush=True)
