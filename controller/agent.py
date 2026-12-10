"""Build the provider-independent request for a model proposed SQL revision."""

from __future__ import annotations

from typing import Any

from pathlib import Path
from typing import Protocol

from harness.contracts import model_inputs, modules
from pipelines.common.product_layout import read_files

PROCEDURE = ".agents/skills/pipeline-diagnostics/SKILL.md"


class Generator(Protocol):
    """Describe a worker that proposes edits from an approved job context."""

    def __call__(self, job: Path, context: dict[str, Any]) -> dict[str, Any]:
        """Return a repair, an owner question, or a blocker for this pipeline."""
        ...


def generation_request(
    job: Path,
    contract: dict[str, Any],
    queries: dict[str, str],
    failure: dict[str, Any] | None,
    clarification: str | None,
    model_guidance: str,
) -> dict[str, Any]:
    """Assemble approved definitions and failure evidence for the worker."""
    approved = read_files(job / "approved", contract, require_models=False)
    quality_files = {
        path: text for path, text in approved.items() if path.endswith("/layer.yaml") or "/checks/" in path
    }
    return {
        "quality_definitions": quality_files,
        "contract": contract,
        "models": modules(contract),
        "required_inputs": model_inputs(contract),
        "instructions": (
            "Return the complete contents of each missing or faulty module. "
            "Use the failed baseline receipt to identify the failing behavior. Apply the smallest model change that satisfies the same approved case. Use the approved contract and declared inputs. "
            "Ask the owner when a business decision is unresolved. " + model_guidance
        ),
        "sql_style": (job / "approved" / ".sqlfluff").read_text(),
        "candidate": queries,
        "acceptance_failure": failure,
        "approved_clarification": clarification,
        "diagnostic_procedure": (job / "approved" / PROCEDURE).read_text(),
    }


def validate_response(response: object) -> dict[str, Any]:
    """Validate the proposed action and restrict edits to approved models."""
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
