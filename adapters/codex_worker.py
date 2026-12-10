"""Request schema-constrained SQL proposals from a read-only Codex process."""

from __future__ import annotations

import json
import subprocess
import typing
from pathlib import Path


def propose(job: Path, context: dict[str, typing.Any]) -> dict[str, typing.Any]:
    """The read-only Codex worker proposes SQL. The controller owns file writes."""
    models = context["models"]
    sql_edit = {
        "type": "object",
        "additionalProperties": False,
        "properties": {"model": {"type": "string", "enum": list(models)}, "sql": {"type": "string"}},
        "required": ["model", "sql"],
    }
    fields = {
        "action": {"type": "string", "enum": ["repair", "needs_input", "blocked"]},
        "message": {"type": "string"},
        "edits": {"type": "array", "items": sql_edit},
    }
    schema = job / "response.schema.json"
    schema.write_text(
        json.dumps({"type": "object", "properties": fields, "required": list(fields), "additionalProperties": False})
    )
    output = job / "agent-response.json"
    output.unlink(missing_ok=True)
    prompt = (
        "Propose the SQL edits, question, or blocker for this approved pipeline. "
        "Work from the supplied context only.\n" + json.dumps(context)
    )
    log = job / "agent.log"
    with log.open("ab") as stream:
        result = subprocess.run(
            [
                "codex",
                "exec",
                "--ephemeral",
                "--ignore-user-config",
                "--skip-git-repo-check",
                "--sandbox",
                "read-only",
                "--output-schema",
                str(schema),
                "-o",
                str(output),
                "-",
            ],
            input=prompt.encode(),
            cwd=job / "candidate",
            stdout=stream,
            stderr=stream,
            timeout=240,
        )
    if result.returncode or not output.exists():
        raise RuntimeError(f"Codex returned {result.returncode}; see {log}")
    return json.loads(output.read_text())
