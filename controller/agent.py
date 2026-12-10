import json
import subprocess

from harness.contracts import modules

PROCEDURE = ".agents/skills/pipeline-diagnostics/SKILL.md"


def turn(job, contract, queries, failure, clarification):
    """The read-only Codex worker proposes SQL. The controller owns file writes."""
    models = modules(contract)
    sql_edit = {
        "type": "object", "additionalProperties": False,
        "properties": {"model": {"type": "string", "enum": list(models)},
                       "sql": {"type": "string"}},
        "required": ["model", "sql"],
    }
    fields = {"action": {"type": "string", "enum": ["repair", "needs_input", "blocked"]},
              "message": {"type": "string"}, "edits": {"type": "array", "items": sql_edit}}
    schema = job / "response.schema.json"
    schema.write_text(json.dumps({"type": "object", "properties": fields,
                                  "required": list(fields), "additionalProperties": False}))
    output = job / "agent-response.json"
    output.unlink(missing_ok=True)
    name = contract["id"]
    context = {
        "contract": contract,
        "models": models,
        "required_inputs": {f"trusted_{name}": f"raw_{name}", f"refined_{name}": f"trusted_{name}",
                            f"published_{name}": f"refined_{name}"},
        "candidate": queries, "acceptance_failure": failure, "approved_clarification": clarification,
        "diagnostic_procedure": (job / "approved" / PROCEDURE).read_text(),
    }
    prompt = ("Generate or repair the three DuckDB SELECT queries for the approved pipeline. "
              "Return one complete SQL SELECT for each missing or faulty model. Every model reads "
              "only its immediate input from required_inputs. Trusted returns DISTINCT input rows "
              "in declared column order. Refined implements intent. Published exposes exactly the "
              "declared output names, types and order, casting aggregates if needed (SUM of BIGINT "
              "returns HUGEINT). Raw and trusted expose only the contract input columns. Generalize "
              "the business rule beyond the example rows. Use needs_input for an unresolved "
              "business decision. Use only this supplied context.\n" + json.dumps(context))
    log = job / "agent.log"
    with log.open("ab") as stream:
        result = subprocess.run(
            ["codex", "exec", "--ephemeral", "--ignore-user-config",
             "--skip-git-repo-check", "--sandbox", "read-only",
             "--output-schema", str(schema), "-o", str(output), "-"],
            input=prompt.encode(), cwd=job / "candidate", stdout=stream, stderr=stream,
            timeout=240)
    if result.returncode or not output.exists():
        raise RuntimeError(f"Codex returned {result.returncode}; see {log}")
    return json.loads(output.read_text())
