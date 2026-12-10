"""Run the pinned local linters and return stable, source-relative diagnostics."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import typing
from pathlib import Path
from tempfile import TemporaryDirectory

from sqlglot.errors import SqlglotError

from harness.contracts import load_contract, modules
from pipelines.common.product_layout import STAGES, read_files

ROOT = Path(__file__).resolve().parents[1]
INLINE_CONFIG = re.compile(r"^\s*--\s*sqlfluff\s*:", re.IGNORECASE)


def _lint(tool: typing.Any, args: typing.Any, cwd: typing.Any) -> tuple[typing.Any, typing.Any]:
    # -I keeps user packages and a checkout's Python modules off the import path.
    """Run the isolated linter and require a structured JSON report."""
    result = subprocess.run(
        [sys.executable, "-I", "-m", tool, *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
        env={"HOME": str(cwd), "PATH": os.defpath, "LC_ALL": "C"},
    )
    if result.returncode not in (0, 1):
        raise RuntimeError(f"{tool} failed ({result.returncode}): {result.stderr[-1000:]}")
    try:
        records = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"{tool} produced no valid report: {result.stderr[-1000:]}") from exc
    if not isinstance(records, list):
        raise RuntimeError(f"{tool} returned an invalid report")
    return records, result.returncode


def _diagnostic(
    tool: typing.Any, path: Path | str, line: int, column: int, code: str, message: str
) -> dict[str, typing.Any]:
    """Attach a source location and rule identifier to a finding."""
    return dict(tool=tool, path=str(path), line=line, column=column, code=code, message=message)


def sql_check(candidate: Path, contract: dict) -> list:
    """Lint the declared models outside the candidate's config and ignore tree."""
    base = Path(candidate).resolve()
    paths = set(modules(contract).values())
    if (base / "contracts" / contract["id"]).is_dir():
        approved = read_files(base, contract, require_models=False)
        paths.update(path for path in approved if path.endswith(".sql"))
    return _sql_paths(base, paths)


def sql_documentation_issue(path: str | Path, sql: str) -> dict[str, typing.Any] | None:
    """Require a leading purpose comment across both SQL dialects."""
    header = sql.lstrip().splitlines()[:1]
    words = re.findall(r"[a-zA-Z]+", header[0][2:].lower()) if header and header[0].startswith("--") else []
    if len(words) < 2 or words[0] in {"todo", "tbd", "fixme", "placeholder", "noqa", "sqlfluff"}:
        return _diagnostic(
            "watermark", path, 1, 1, "SQL_DOC", "Start with a -- comment explaining the purpose of this SQL."
        )
    return None


def format_duckdb_paths(base: Path, paths: typing.Iterable[str]) -> list[dict[str, typing.Any]]:
    """Fix SQLFluff layout in isolated copies, then report any remaining findings."""
    return _sql_paths(Path(base).resolve(), paths, fix=True)


def _sql_paths(base: Path, paths: typing.Iterable[str], *, fix: bool = False) -> list[dict[str, typing.Any]]:
    """Run SQLFluff once over the supplied workspace-relative paths."""
    diagnostics = []
    with TemporaryDirectory() as temp:
        work = Path(temp)
        staged: dict[str, str] = {}
        for name in sorted(paths):
            path = (base / name).resolve()
            if base not in path.parents or not path.is_file():
                diagnostics.append(
                    _diagnostic(
                        "sqlfluff",
                        name,
                        1,
                        1,
                        "MODEL_FILE",
                        "Expected a SQL file inside the candidate.",
                    )
                )
                continue
            try:
                sql = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                diagnostics.append(_diagnostic("sqlfluff", name, 1, 1, "ENCODING", "Model must be UTF-8 SQL."))
                continue
            # SQLFluff's disable_noqa does not disable its in-file config parser.
            # Reject overrides before the tool sees them, even in a multiline literal.
            override = next(
                ((i, line.index("--") + 1) for i, line in enumerate(sql.splitlines(), 1) if INLINE_CONFIG.match(line)),
                None,
            )
            if override:
                diagnostics.append(
                    _diagnostic(
                        "sqlfluff",
                        name,
                        *override,
                        "INLINE_CONFIG",
                        "Use the approved SQLFluff configuration.",
                    )
                )
                continue
            issue = sql_documentation_issue(name, sql)
            if issue:
                diagnostics.append(issue)
            filename = f"model_{len(staged)}.sql"
            (work / filename).write_text(sql, encoding="utf-8")
            staged[filename] = name

        if staged:
            options = [
                "--config",
                str(ROOT / ".sqlfluff"),
                "--ignore-local-config",
                "--disregard-sqlfluffignores",
                "--disable-progress-bar",
                "--processes",
                "1",
            ]
            if fix:
                result = subprocess.run(
                    [sys.executable, "-I", "-m", "sqlfluff", "fix", *options, *staged],
                    cwd=work,
                    capture_output=True,
                    text=True,
                    timeout=120,
                    env={"HOME": str(work), "PATH": os.defpath, "LC_ALL": "C"},
                )
                if result.returncode not in (0, 1):
                    raise RuntimeError(f"SQLFluff fix failed ({result.returncode}): {result.stderr[-1000:]}")
                for filename, relative in staged.items():
                    fixed = (work / filename).read_bytes()
                    path = base / relative
                    if path.read_bytes() != fixed:
                        path.write_bytes(fixed)
            records, status = _lint(
                "sqlfluff",
                [
                    "lint",
                    *options,
                    "--disable-noqa",
                    "--format",
                    "json",
                    *staged,
                ],
                work,
            )
            if sorted(row["filepath"] for row in records) != sorted(staged):
                raise RuntimeError("SQLFluff did not report every supplied model exactly once")
            violations = [
                _diagnostic(
                    "sqlfluff",
                    staged[row["filepath"]],
                    v["start_line_no"],
                    v["start_line_pos"],
                    v["code"],
                    v["description"],
                )
                for row in records
                for v in row["violations"]
            ]
            if bool(status) != bool(violations):
                raise RuntimeError("SQLFluff exit status disagrees with its diagnostics")
            diagnostics.extend(violations)
    return sorted(diagnostics, key=lambda d: (d["path"], d["line"], d["column"], d["code"]))


def product_check(workspace: Path, name: str) -> list:
    """Collect actionable static diagnostics without running a delivery."""
    from pipelines.common.product_runtime import compile_stage_sql

    base = Path(workspace).resolve()
    try:
        contract = load_contract(base, name)
    except (OSError, ValueError) as exc:
        return [dict(tool="contract", pipeline=name, path=f"contracts/{name}", message=str(exc))]
    paths = set(modules(contract).values())
    issues = []
    try:
        approved = read_files(base, contract, require_models=False)
    except (OSError, ValueError) as exc:
        issues.append(dict(tool="product_layout", pipeline=name, message=str(exc)))
    else:
        paths.update(path for path in approved if path.endswith(".sql"))
        for stage in STAGES:
            try:
                compile_stage_sql(base, contract, stage)
            except (OSError, ValueError, SqlglotError) as exc:
                issues.append(
                    dict(
                        tool="dependency_check",
                        pipeline=name,
                        stage=stage,
                        path=f"pipelines/{stage}/{name}",
                        message=str(exc),
                    )
                )
    issues.extend(_sql_paths(base, paths))
    return issues


def python_check(root: Path) -> list:
    """Lint repository Python under a fixed Ruff profile without modifying files."""
    base = Path(root).resolve(strict=True)
    with TemporaryDirectory() as temp:
        records, status = _lint(
            "ruff",
            [
                "check",
                "--isolated",
                "--no-cache",
                "--no-respect-gitignore",
                "--ignore-noqa",
                "--target-version",
                "py39",
                "--select",
                "E4,E7,E9,F",
                "--output-format",
                "json",
                str(base),
            ],
            Path(temp),
        )
    if bool(status) != bool(records):
        raise RuntimeError("Ruff exit status disagrees with its diagnostics")
    diagnostics = [
        _diagnostic(
            "ruff",
            Path(item["filename"]).relative_to(base),
            item["location"]["row"],
            item["location"]["column"],
            item["code"],
            item["message"],
        )
        for item in records
    ]
    return diagnostics


def python_format(root: Path, paths: typing.Iterable[Path], *, write: bool) -> list[typing.Any]:
    """Use Ruff's list of changed files to produce stable working-tree or staged diagnostics."""
    if not paths:
        return []
    args = [
        sys.executable,
        "-I",
        "-m",
        "ruff",
        "format",
        "--isolated",
        "--no-cache",
        "--target-version",
        "py39",
        "--line-length",
        "120",
        "--no-respect-gitignore",
    ]
    if not write:
        args.append("--check")
    result = subprocess.run([*args, "--", *paths], cwd=root, text=True, capture_output=True)
    if result.returncode == 0:
        return []
    lines = [
        line.removeprefix("Would reformat: ")
        for line in result.stdout.splitlines()
        if line.startswith("Would reformat: ")
    ]
    if write or result.returncode != 1 or not lines:
        raise RuntimeError(result.stderr or result.stdout or "Ruff formatter failed")
    return [
        dict(tool="ruff", code="FORMAT", path=name, line=1, column=1, message="Run scripts/format-code --write.")
        for name in lines
    ]


def framework_check(root: Path) -> list[dict[str, typing.Any]]:
    """Check Python documentation, lint and dependencies before a local code build."""
    from harness.architecture_rules import check_architecture
    from harness.code_docs import check_python_docs

    base = Path(root).resolve()
    # Use Ruff's file selection so the lint and documentation gates inspect the same authored Python.
    args = [
        sys.executable,
        "-I",
        "-m",
        "ruff",
        "check",
        "--show-files",
        "--isolated",
        "--no-respect-gitignore",
        "--no-cache",
        str(base),
    ]
    output = subprocess.check_output(args, text=True, cwd=base)
    paths = [Path(line).relative_to(base) for line in output.splitlines() if line.endswith(".py")]
    return (
        python_check(base)
        + python_format(base, paths, write=False)
        + check_python_docs(base, paths)
        + check_architecture(base, paths)
    )
