"""Build the provider-independent request for a model proposed SQL revision."""
from pathlib import Path
from typing import Protocol

from harness.contracts import modules

PROCEDURE = ".agents/skills/pipeline-diagnostics/SKILL.md"


class Generator(Protocol):
    def __call__(self, job: Path, context: dict) -> dict:
        """Return a repair, an owner question, or a blocker for this pipeline."""
        ...


def generation_request(job, contract, queries, failure, clarification):
    name = contract["id"]
    return {
        "contract": contract, "models": modules(contract),
        "required_inputs": {f"trusted_{name}": f"raw_{name}", f"refined_{name}": f"trusted_{name}",
                            f"published_{name}": f"refined_{name}"},
        "instructions": (
            "Generate complete DuckDB SELECT replacements for missing or faulty models. "
            "Each model reads only its declared input. Trusted returns DISTINCT input rows "
            "in declared column order. Raw and trusted expose only contract input columns. "
            "Refined implements intent. Published exposes the exact output names, types and order. "
            "Cast aggregates where needed (SUM of BIGINT returns HUGEINT). Generalize from "
            "the examples. Use needs_input for unresolved business meaning."
        ),
        "sql_style": (job / "approved" / ".sqlfluff").read_text(),
        "candidate": queries, "acceptance_failure": failure,
        "approved_clarification": clarification,
        "diagnostic_procedure": (job / "approved" / PROCEDURE).read_text(),
    }


def validate_response(response):
    if not isinstance(response, dict) or response.keys() != {"action", "message", "edits"}:
        raise ValueError("Worker must return an object with action, message, and edits")
    action, message, edits = response["action"], response["message"], response["edits"]
    if not isinstance(message, str) or not isinstance(edits, list):
        raise ValueError("Worker message must be text and edits must be an array")
    if action in ("needs_input", "blocked"):
        if not message.strip() or edits:
            raise ValueError("Worker question or blocker requires a message and empty edits")
    elif action == "repair":
        if not edits or not all(isinstance(e, dict) and e.keys() == {"model", "sql"} for e in edits):
            raise ValueError("Worker repair requires complete model and SQL replacements")
    else:
        raise ValueError("Unknown worker action")
    return response
