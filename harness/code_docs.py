"""Inspect Python documentation without importing or executing the source."""

from __future__ import annotations

import ast
import re
import tokenize
import typing
from pathlib import Path


def check_python_docs(root: Path, paths: typing.Iterable[Path | str]) -> list[dict[str, typing.Any]]:
    """Report missing descriptions on modules, classes, and every function, including tests."""
    root = Path(root).absolute()
    issues = []
    for name in sorted(set(map(Path, paths))):
        path = root / name
        relative = str(name.relative_to(root)) if name.is_absolute() and name.is_relative_to(root) else str(name)

        def report(line: int, column: typing.Any, code: str, message: str) -> None:
            """Keep the filename and coordinates alongside each failed rule."""
            issues.append(dict(tool="python-docs", path=relative, line=line, column=column, code=code, message=message))

        try:
            if not path.resolve().is_relative_to(root.resolve()):
                raise ValueError("Python source resolves outside the repository")
            with tokenize.open(path) as source:
                tree = ast.parse(source.read(), filename=relative)
        except (OSError, ValueError, SyntaxError) as exc:
            report(getattr(exc, "lineno", None) or 1, getattr(exc, "offset", None) or 1, "PYDOC_SOURCE", str(exc))
            continue

        for node in ast.walk(tree):
            if not isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            label = getattr(node, "name", "module")
            words = re.findall("[a-z]+", (ast.get_docstring(node) or "").lower())
            if (
                len(words) < 3
                or words[0] in {"todo", "tbd", "fixme", "placeholder"}
                or words == re.findall("[a-z]+", label.lower())
            ):
                report(
                    getattr(node, "lineno", 1),
                    getattr(node, "col_offset", 0) + 1,
                    "PYDOC_DESCRIPTION",
                    f"Describe the purpose or behavior of {label}.",
                )
    return sorted(issues, key=lambda item: (item["path"], item["line"], item["column"]))
