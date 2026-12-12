"""Invoke the independent local verifier in the approved job bundle."""

from collections.abc import Mapping
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from harness.contracts import contract_path, load_contract, modules
from pipelines.common.product_layout import read_files, workspace_file


def check(approved: Path, name: str, snapshot: Path, env: Mapping[str, str]) -> subprocess.CompletedProcess[str]:
    """Construct an isolated verifier workspace from approved definitions and candidate SQL."""
    seed = int.from_bytes(hashlib.sha256(env["PIPE_TRACE_JOB"].encode()).digest()[:4], "big")

    def run(workspace: Path) -> subprocess.CompletedProcess[str]:
        """Invoke the approved verifier with this job's reproducible seed."""
        return subprocess.run(
            [sys.executable, "-B", "-m", "harness.acceptance", name, str(workspace), "--seed", str(seed)],
            cwd=approved,
            env=env,
            timeout=120,
            capture_output=True,
            text=True,
        )

    contract = load_contract(approved, name)

    # A snapshot contains only worker-owned SQL. Add its approved dependencies so the
    # independent verifier uses exactly the same strict reader as an installed pipeline.
    with TemporaryDirectory() as tmp:
        workspace = Path(tmp)
        definitions = read_files(approved, contract, require_models=False)
        relative = contract_path(approved, name).relative_to(approved)
        for path in [relative, *definitions]:
            (workspace / path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(approved / path, workspace / path)
        for path in modules(contract).values():
            candidate = workspace_file(snapshot.resolve(), path)
            if candidate.is_file():
                shutil.copyfile(candidate, workspace / path)
        return run(workspace)


def verify_snapshot(workspace, name):
    """Use the same independent CLI verifier for frozen local and scheduled packages."""
    cli = Path(__file__).resolve().parents[1] / "cli.py"
    with TemporaryDirectory() as state:
        env = {key: value for key, value in os.environ.items() if not key.startswith("PIPE_TRACE_")}
        result = subprocess.run(
            [sys.executable, str(cli), "--workspace", str(workspace), "verify", name, "--seed", "42"],
            env={**env, "PIPE_STATE_DIR": state},
            capture_output=True,
            text=True,
        )
    try:
        receipt = json.loads(result.stdout)
    except ValueError as exc:
        raise ValueError("Pipeline verifier returned no readable receipt") from exc
    if result.returncode or receipt.get("passed") is not True:
        raise ValueError(f"Pipeline verify failed at {receipt.get('failed')}: {receipt.get('error')}")
    receipt.pop("journal", None)
    return receipt
