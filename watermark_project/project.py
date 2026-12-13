"""Translate one author folder into the same version 2 product used by the factory."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml

from controller import jobs, runner
from controller.verifier import verify_snapshot
from harness.contracts import identifier, mapping, modules, read_contract, validate
from harness.metadata import parse_yaml, yaml_text
from harness.standards import sql_check
from pipelines.common.product_layout import STAGES, generated_files, read_files, revision_for_files, workspace_file

DEMOS = Path(__file__).resolve().parents[1] / "demo"
DEFAULTS = {"version": 1, "warehouse": "duckdb", "max_input_bytes": 67108864}
OPTIONS = ("retry", "sla", "file_watch", "source_control", "outbox", "schema")


def initialize(root):
    """Keep private catalogs, inputs and receipts out of the project's Git history."""
    marker = workspace_file(root, "watermark.yaml")
    if marker.exists():
        raise ValueError("Project already initialized")
    ignore = workspace_file(root, ".gitignore")
    if not ignore.exists() or ".watermark/" not in ignore.read_text().splitlines():
        with ignore.open("a") as file:
            file.write("\n.watermark/\n")
    jobs.atomic(marker, yaml_text(DEFAULTS))


def discover(start, command):
    """Resolve paths from the nearest project even when invoked inside a pipeline."""
    root = next((p for p in (start, *start.parents) if (p / "watermark.yaml").exists()), None)
    if command == "init" or (command == "create" and root is None):
        initialize(start)
        root = start
    if root is None:
        raise ValueError("Run watermark init in your project directory first")
    config = parse_yaml(workspace_file(root, "watermark.yaml").read_text())
    mapping(config, DEFAULTS, "watermark.yaml")
    if type(config["version"]) is not int or config["version"] != 1 or config["warehouse"] != "duckdb":
        raise ValueError("This installation supports version 1 projects on DuckDB")
    limit = config["max_input_bytes"]
    if type(limit) is not int or limit < 1:
        raise ValueError("max_input_bytes must be a positive integer")
    return root, limit


def scaffold(root, name, template):
    """Copy only author-owned fields and SQL from a runnable, reviewed example."""
    product = workspace_file(root, f"pipelines/{name}/pipeline.yaml").parent
    if product.exists():
        raise ValueError(f"Pipeline folder already exists: {product}")
    demo = DEMOS / template
    contract = read_contract(demo / "contracts" / template / "contract.yaml")
    contract["id"] = name
    files = {
        "README.md": f"# {name}\n\nStarted from {template}. Review pipeline.yaml, tests and both transforms together.\n\nRun `watermark verify {name}` before deployment.\n"
    }
    for key, filename in (("cases", "examples"), ("rejections", "rejections")):
        files[f"tests/{filename}.yaml"] = yaml.safe_dump(
            contract.pop(key, []), sort_keys=False, default_flow_style=None, allow_unicode=True, width=100
        )
    if template == "equipment":
        contract["input"] = "input.csv"
        files["input.csv"] = (demo / "input.csv").read_text()
    else:
        contract["input"] = "outbox"
    layers = {}
    for stage in STAGES:
        layer = demo / "pipelines" / stage / template
        settings = parse_yaml((layer / "layer.yaml").read_text())
        options = {key: settings[key] for key in OPTIONS if key in settings and key != "schema"}
        if options:
            layers[stage] = options
        queries = sorted(layer.glob("checks/*.sql"))
        if stage != "raw":
            queries.append(layer / "transform.sql")
        for sql in queries:
            files[f"{stage}/{sql.relative_to(layer)}"] = sql.read_text().replace("_" + template, "_" + name)
    contract["stages"] = layers
    files["pipeline.yaml"] = yaml_text(contract)
    product.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=product.parent) as temp:
        folder = Path(temp).resolve()
        runner.save_files(folder, files)
        for stage in STAGES:
            (folder / stage / "checks").mkdir(parents=True, exist_ok=True)
        folder.rename(product)
    if contract["input"] == "outbox":
        from demo.store_returns.seed import seed

        source = workspace_file(root, f".watermark/local/sources/{name}.sqlite")
        if not source.exists():
            seed(source)
    return {"pipeline": name, "folder": str(product), "template": template}


@dataclass(frozen=True)
class Plan:
    """Locate a content-addressed expansion of the current author files."""

    name: str
    workspace: Path
    contract: dict
    source: Path | None
    duckdb_table: str | None = None

    def verified(self):
        """Reject unreadable, stale or mismatched local proof, even if a file exists."""
        if not self.proof.is_file():
            return False
        try:
            proof = json.loads(self.proof.read_text())
            return proof["passed"] is True and proof["lineage"]["product_revision"] == self.workspace.name
        except (ValueError, KeyError, TypeError):
            return False

    @property
    def declaration(self):
        """Locate the canonical declaration consumed by the existing controller."""
        return self.workspace / "contracts" / self.name / "contract.yaml"

    @property
    def proof(self):
        """Only associate a verification result with the exact revision tested."""
        return self.workspace / "verification.json"


def compile_plan(root, name):
    """Validate one declaration, expand its stages and freeze the SQL and test fixtures."""
    folder = root / "pipelines" / identifier(name)
    definition = parse_yaml(workspace_file(folder, "pipeline.yaml").read_text())
    if not isinstance(definition, dict) or definition.get("id") != name:
        raise ValueError("pipeline.yaml id must match its folder")
    layers = definition.pop("stages", {})
    mapping(layers, [], "stages", STAGES)
    connection = definition.pop("input", None)
    duckdb_table = None
    if isinstance(connection, dict):
        mapping(connection, ("duckdb", "table"), "DuckDB input")
        duckdb_table = identifier(connection["table"])
        connection = connection["duckdb"]
        if (
            not isinstance(connection, str)
            or not connection.endswith(".duckdb")
            or definition.get("source", {}).get("kind") != "csv"
        ):
            raise ValueError("A DuckDB snapshot needs a project .duckdb file and CSV release encoding")
    if not isinstance(connection, str) or not connection:
        raise ValueError("Specify input as a relative file, outbox or watched")
    if "cases" in definition or "rejections" in definition:
        raise ValueError("Keep examples and rejections in tests/")
    for key, filename in (("cases", "examples"), ("rejections", "rejections")):
        definition[key] = parse_yaml(workspace_file(folder, f"tests/{filename}.yaml").read_text())
    contract = validate(definition)
    for stage, options in layers.items():
        mapping(options, [], stage, OPTIONS)
    if (connection == "watched") != ("file_watch" in layers.get("raw", {})):
        raise ValueError("Watched input requires stages.raw.file_watch and input: watched")
    if connection == "outbox" and contract["source"]["kind"] != "sqlite":
        raise ValueError("An outbox requires a SQLite source")
    if connection != "outbox" and {"outbox", "source_control"}.intersection(layers.get("raw", {})):
        raise ValueError("Raw outbox settings and source_control require input: outbox")
    source = (
        None if connection in ("outbox", "watched") else workspace_file(root if duckdb_table else folder, connection)
    )
    files = generated_files(contract, {s: opts["schema"] for s, opts in layers.items() if "schema" in opts})
    for stage in STAGES:
        target = f"pipelines/{stage}/{name}"
        layer = f"{target}/layer.yaml"
        metadata = parse_yaml(files[layer])
        metadata.update(layers.get(stage, {}))
        checks = folder / stage / "checks"
        if checks.resolve() != checks:
            raise ValueError(f"Unexpected symlink in checks directory: {stage}")
        if checks.exists() and not checks.is_dir():
            raise ValueError(f"Expected a directory at {checks}")
        for path in sorted(checks.glob("*.sql")):
            relative = f"checks/{path.name}"
            metadata.setdefault("custom_checks", []).append({"name": identifier(path.stem), "sql": relative})
            files[f"{target}/{relative}"] = workspace_file(folder, f"{stage}/{relative}").read_text()
        files[layer] = yaml_text(metadata)
        if stage != "raw":
            files[f"{target}/transform.sql"] = workspace_file(folder, f"{stage}/transform.sql").read_text()
    revision = revision_for_files(files, contract)
    workspace = workspace_file(root, f".watermark/build/{name}/{revision}/verification.json").parent
    if not workspace.exists():
        files[f"contracts/{name}/contract.yaml"] = yaml_text(contract)
        workspace.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=workspace.parent) as temp:
            generated = Path(temp).resolve()
            runner.save_files(generated, files)
            read_files(generated, contract)
            generated.rename(workspace)
    else:
        for relative, contents in files.items():
            path = workspace_file(workspace, relative)
            if not path.exists() or path.read_text() != contents:
                raise ValueError(
                    f"Compiled file differs from its revision: {path}. Remove the generated revision and rebuild"
                )
        # Compare the cached contract by meaning and field order, preserving the original release bytes.
        read_files(workspace, contract)
    return Plan(name, workspace, contract, source, duckdb_table)


def build(plan):
    """Check the expanded definitions and models without calling a coding service."""
    problems = sql_check(plan.workspace, plan.contract)
    if problems:
        raise ValueError(f"SQL check failed: {problems[0]}")
    return {"workspace": str(plan.workspace), "revision": plan.workspace.name}


def verify(plan):
    """Write a proof only after independent acceptance of this exact workspace."""
    plan.proof.unlink(missing_ok=True)
    receipt = verify_snapshot(plan.workspace, plan.name)
    jobs.atomic(plan.proof, json.dumps(receipt))
    return receipt


def repair(root, plan, command, answer):
    """Run an explicitly selected worker and apply only independently accepted edits."""
    if not command:
        raise ValueError("Expected a nonempty worker command")
    directory = workspace_file(root, ".watermark/jobs/launch.lock").parent
    directory.mkdir(exist_ok=True)
    workspace = directory / "workspaces" / plan.workspace.name
    files = read_files(plan.workspace, plan.contract)
    files.update(runner.candidate_files(plan.workspace, plan.contract))
    files[f"contracts/{plan.name}/contract.yaml"] = plan.declaration.read_text()
    runner.save_files(workspace, files)
    job = runner.start(
        workspace, directory, plan.name, 3, "Implement the approved examples", command, retry_terminal=True
    )
    if answer:
        jobs.record_answer(directory, job, answer)
    runner.run(directory, job)
    row = jobs.read(directory, job)
    if row["status"] != "accepted":
        raise ValueError(f"Job {job} {row['status']}: {row['detail']}")
    if compile_plan(root, plan.name) != plan:
        raise ValueError("Author files changed while the worker ran. Start a new build")
    result = runner.apply(workspace, directory, job)
    edits = {}
    for model in modules(plan.contract).values():
        if model in result["changed"]:
            stage = Path(model).parts[1]
            edits[f"pipelines/{plan.name}/{stage}/transform.sql"] = (workspace / model).read_text()
    runner.save_files(root, edits)
    installed = compile_plan(root, plan.name)
    jobs.atomic(installed.proof, row["detail"])
    return dict(result, workspace=str(installed.workspace), revision=installed.workspace.name)
