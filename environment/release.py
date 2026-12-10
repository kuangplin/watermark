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

from harness.layout import DAG, artifacts, read_artifacts
from harness.contracts import contract_path, identifier, modules, read_contract


ROOT = Path(__file__).resolve().parents[1]
CATALOG = "scheduled-releases.sqlite"


def digest(contents):
    """Fingerprint exact bytes for catalog identity and retry integrity checks."""
    return hashlib.sha256(contents).hexdigest()


def capture(contract_file, model_root, source):
    """Read the exact contract, queries and source that will become a release."""
    contract_text = contract_file.read_bytes().decode()
    contract = json.loads(contract_text)
    pipeline = identifier(contract["id"])
    files = {str(contract_path(Path(), pipeline)): contract_text}
    for model in modules(contract).values():
        files[model] = (model_root / model).read_bytes().decode()
    files.update(read_artifacts(model_root, contract))
    files[DAG] = (ROOT / DAG).read_text()
    contents = source.read_bytes()
    manifest = json.dumps({"version": 2, "pipeline": pipeline, "files": files,
                           "input_sha256": digest(contents), "input_name": source.name},
                          sort_keys=True).encode()
    return manifest, contents


def materialize(workspace, manifest):
    """Only write the contract and model paths declared by the factory."""
    name = manifest["pipeline"]
    contract_file = contract_path(workspace, name)
    files = manifest["files"]
    relative = str(contract_file.relative_to(workspace))
    contract_file.parent.mkdir(parents=True)
    contract_file.write_bytes(files[relative].encode())
    contract = read_contract(contract_file)
    support = artifacts(contract)
    expected = {relative, *modules(contract).values()}
    version = manifest["version"]
    if version == 2:
        expected.update([DAG, *support])
        if any(files.get(path) != content for path, content in support.items()):
            raise ValueError("Scheduled manifest, DDL or quality check differs from the contract")
    elif version != 1:
        raise ValueError("Unsupported scheduled release version")
    if contract["id"] != name or set(files) != expected:
        raise ValueError("Invalid scheduled model paths or contract")
    for model in (*modules(contract).values(), *support):
        path = workspace / model
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((support[model] if model in support else files[model]).encode())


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
    if manifest["version"] == 2 and (dag != Path(DAG).stem or manifest["files"].get(DAG) != (ROOT / DAG).read_text()):
        raise ValueError("Scheduled DAG differs from the release binding")
    input_hash = digest(source_bytes)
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
    return release_id


def deliver(data, dag, run, attempt):
    """Bind once per Airflow run; retry using the same verified bytes even after promotion."""
    if attempt < 1:
        raise ValueError("Invalid Airflow task attempt")
    with closing(sqlite3.connect((data / CATALOG).as_uri() + "?mode=rw", uri=True, timeout=30)) as con:
        with con:
            con.execute("""INSERT INTO assignments (dag,run,release_id,input_sha256)
                           SELECT a.dag,?,r.id,r.input_sha256 FROM active a JOIN releases r ON r.id=a.release_id
                           WHERE a.dag=? AND ?=1 ON CONFLICT(dag,run) DO NOTHING""", (run, dag, attempt))
            row = con.execute("""SELECT a.release_id,a.input_sha256,r.manifest,r.input FROM assignments a
                                 JOIN releases r ON r.id=a.release_id WHERE a.dag=? AND a.run=?""",
                              (dag, run)).fetchone()
    if row is None:
        raise ValueError(f"No verified release binding for {dag}/{run} on attempt {attempt}. "
                         "Start a new DAG run if the first attempt predates release pinning.")
    release_id, input_hash, manifest_bytes, source_bytes = row
    if digest(manifest_bytes) != release_id or digest(source_bytes) != input_hash:
        raise ValueError("Scheduled release integrity check failed")
    manifest = json.loads(manifest_bytes)
    if manifest["input_sha256"] != input_hash or Path(manifest["input_name"]).name != manifest["input_name"]:
        raise ValueError("Invalid scheduled input manifest")
    with TemporaryDirectory() as temp:
        workspace = Path(temp) / "workspace"
        materialize(workspace, manifest)
        source = Path(temp) / "input" / manifest["input_name"]
        source.parent.mkdir()
        source.write_bytes(source_bytes)
        result = pipe(workspace, "ingest", manifest["pipeline"], str(source), str(data / "warehouse.duckdb"))
    return {**result, "release_id": release_id, "input_sha256": input_hash}


if __name__ == "__main__":
    print(json.dumps(deliver(Path(os.environ["WATERMARK_DATA"]), sys.argv[1], sys.argv[2], int(sys.argv[3])), indent=2), flush=True)
