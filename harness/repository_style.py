"""Check and format authored repository files using the same paths in Git and the working tree."""

from __future__ import annotations

import os
import subprocess
import sys
import typing
from collections.abc import Iterable
from pathlib import Path

from harness.documentation_impact import update_references
from harness.readme_maps import check_maps
from harness.standards import python_format


def working_paths(root: Path) -> list[Path]:
    """Return tracked and new, nonignored regular files within this checkout."""
    output = subprocess.check_output(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=root)
    return sorted({Path(os.fsdecode(name)) for name in output.split(b"\0") if name})


def type_check(root: Path, paths: Iterable[Path]) -> list[dict[str, str]]:
    """Run mypy over all supplied Python sources with the repository policy."""
    sources = sorted(
        str(path)
        for path in paths
        if path.suffix == ".py" and (root / path).is_file() and not (root / path).is_symlink()
    )
    if not sources:
        return []
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-m",
            "mypy",
            "--config-file",
            "mypy.ini",
            "--",
            *sources,
        ],
        cwd=root,
        text=True,
        capture_output=True,
    )
    if not result.returncode:
        return []
    message = (result.stdout + result.stderr).strip()
    if "No module named mypy" in message:
        message += "\nInstall the pinned type checker: python -m pip install -r requirements-typecheck.txt"
    return [dict(tool="mypy", code="PYTHON_TYPES", message=message)]


def check_files(
    root: Path, paths: typing.Iterable[Path], *, write: bool = False, tool_root: Path | None = None
) -> list[dict[str, typing.Any]]:
    """Apply each language policy only to real authored files in the selected tree."""
    from harness.architecture_rules import check_architecture
    from harness.code_docs import check_python_docs
    from harness.sqlite_style import (
        format_sqlite,
        is_sqlite_source,
        sqlite_format_issues,
    )
    from harness.standards import (
        _sql_paths,
        format_duckdb_paths,
        sql_documentation_issue,
    )

    tool_root = tool_root or root
    files = [
        p
        for p in paths
        if not (root / p).is_symlink()
        and (root / p).is_file()
        and root.resolve() in (root / p).resolve().parents
        and not (
            p.is_relative_to("watermark_console/assets/markdown-it")
            or p.is_relative_to("watermark_console/assets/mermaid")
        )
    ]
    python = [p for p in files if p.suffix == ".py"]
    issues = python_format(root, python, write=write)
    issues.extend(check_python_docs(root, python))
    issues.extend(check_architecture(root, python))
    warehouse = []
    for path in files:
        if path.suffix != ".sql":
            continue
        if not is_sqlite_source(path):
            warehouse.append(str(path))
            continue
        sql = (root / path).read_text()
        if write:
            try:
                formatted = format_sqlite(sql, tool_root=tool_root)
            except ValueError as exc:
                issues.append(
                    dict(
                        tool="sqlite-format",
                        code="SQLITE_FORMAT_PARSE",
                        path=str(path),
                        line=1,
                        column=1,
                        message=str(exc),
                    )
                )
                continue
            if formatted != sql:
                (root / path).write_text(formatted)
                sql = formatted
        issues.extend(sqlite_format_issues(path, sql, tool_root=tool_root))
        doc_issue = sql_documentation_issue(str(path), sql)
        if doc_issue:
            issues.append(doc_issue)
    if warehouse:
        issues.extend((format_duckdb_paths if write else _sql_paths)(root, warehouse))
    if files:
        args = [str(root / "scripts/format-assets"), *(["--write"] if write else []), "--", *map(str, files)]
        result = subprocess.run(
            args,
            cwd=root,
            env={**os.environ, "WATERMARK_FORMAT_TOOLS": str(tool_root), "WATERMARK_PYTHON": sys.executable},
            text=True,
            capture_output=True,
        )
        if result.returncode:
            issues.append(dict(tool="asset-format", code="FORMAT", message=(result.stderr + result.stdout).strip()))
    return issues


def main() -> int:
    """Report diagnostics for the working checkout and optionally apply mechanical formatting."""
    import argparse
    import json

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--write",
        action="store_true",
        help="format source files before checking documentation",
    )
    parser.add_argument("--types-only", action="store_true", help="type-check all authored Python files")
    options = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    paths = working_paths(root)
    issues: list[dict[str, object]] = []
    if not options.types_only:
        issues.extend(check_files(root, paths, write=options.write))
        issues.extend(check_maps(root, [p for p in paths if (root / p).is_file()]))
        issues.extend(update_references(root))
    issues.extend(dict(issue) for issue in type_check(root, paths))
    print(json.dumps({"diagnostics": issues}, indent=2))
    return int(bool(issues))


if __name__ == "__main__":
    sys.exit(main())
