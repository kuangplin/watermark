"""Prepare and independently verify the opt-in scheduler demonstration."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.environ["LAB_DATA"])
CLI = [sys.executable, str(ROOT / "cli.py"), "--workspace", str(DATA / "workspace")]


def freeze(path, contents):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_bytes() != contents:
            raise ValueError(f"Existing lab release differs at {path}. Preserve it and choose a new lab instance.")
        return
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(contents)
    tmp.replace(path)


def main():
    example = ROOT / "examples/golden/equipment"
    subprocess.run([*CLI, "create", "equipment", "--contract", str(example / "contract.json")], check=True)
    for model in sorted(example.glob("pipelines/*/*.sql")):
        freeze(DATA / "workspace" / model.relative_to(example), model.read_bytes())
    result = subprocess.run([*CLI, "verify", "equipment", "--seed", "42"], check=True, capture_output=True)
    receipt = json.loads(result.stdout)
    source = (example / "input.csv").read_bytes()
    digest = hashlib.sha256(source).hexdigest()
    freeze(DATA / "inputs" / (digest + ".csv"), source)
    freeze(DATA / "release.json", json.dumps({"pipeline": "equipment", "input": digest + ".csv",
                                              "sha256": digest}, sort_keys=True).encode())
    print(f"Verified equipment release with {len(receipt['checks'])} checks.", flush=True)


if __name__ == "__main__":
    main()
