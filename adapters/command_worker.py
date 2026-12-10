"""Operator-selected JSON command adapter for model-generated SQL."""

from __future__ import annotations

from typing import Any

import json
import shutil
import subprocess
from pathlib import Path


def resolve(argv: object) -> list[str]:
    """Validate worker arguments and resolve the executable before launching a job."""
    if not isinstance(argv, list) or not argv or not all(isinstance(arg, str) and "\0" not in arg for arg in argv):
        raise ValueError("Worker command must be a nonempty JSON array of strings")
    executable = shutil.which(argv[0])
    if not executable:
        raise ValueError(f"Worker executable not found: {argv[0]!r}")
    return [str(Path(executable).absolute()), *argv[1:]]


class CommandWorker:
    """Exchange a versioned JSON request and response with an external worker."""

    def __init__(self, argv: list[str]) -> None:
        """Keep the approved argument vector for subsequent worker calls."""
        self.argv = argv

    def __call__(self, job: Path, context: dict[str, Any]) -> dict[str, Any]:
        """Submit generation context to the worker and decode its response."""
        envelope = {"version": 1, "task": "generate_sql", "context": context}
        log = job / "agent.log"
        with log.open("ab") as stream:
            result = subprocess.run(
                self.argv,
                input=json.dumps(envelope).encode("utf-8"),
                cwd=job / "candidate",
                stdout=subprocess.PIPE,
                stderr=stream,
                timeout=240,
                shell=False,
            )
        if result.returncode:
            raise RuntimeError(f"Worker returned {result.returncode}; see {log}")
        return json.loads(result.stdout.decode("utf-8"))
