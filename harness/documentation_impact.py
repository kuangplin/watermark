"""Compare operator reference sections with declarations from the selected checkout."""

from __future__ import annotations

import argparse
import ast
import re
import runpy
import typing
from pathlib import Path


def cli_reference(root: Path) -> list[str]:
    """Summarize the actual parser, including command-specific defaults and restrictions."""
    # Read the checked source, not an imported module or timestamp-based bytecode cache.
    app = runpy.run_path(str(root / "cli.py"))["parser"]()
    commands = next(action for action in app._actions if isinstance(action, argparse._SubParsersAction))
    lines = ["## Pipe command reference", "", "| Command | Arguments |", "|---|---|"]
    for name, command in [("(global)", app), *sorted(commands.choices.items())]:
        arguments = []
        for action in command._actions:
            if action.dest == "help" or action is commands:
                continue
            label = ", ".join(action.option_strings) or action.dest
            notes = []
            if action.required:
                notes.append("required")
            if action.choices:
                notes.append("choices " + ", ".join(map(str, action.choices)))
            if action.default is not None:
                default = "factory directory" if action.default == root else str(action.default)
                notes.append("default " + default)
            if action.type:
                notes.append(action.metavar or action.type.__name__)
            arguments.append(f"`{label}`" + (" (" + ", ".join(notes) + ")" if notes else ""))
        for group in command._mutually_exclusive_groups:
            members = ", ".join(action.option_strings[0] for action in group._group_actions)
            arguments.append(("Choose one of " if group.required else "Choose at most one of ") + members)
        lines.append(f"| `{name}` | " + ("<br>".join(arguments) or "None") + " |")
    return lines


def contract_reference(root: Path) -> list[str]:
    """List validator-declared mapping keys and column types without running the validator."""
    tree = ast.parse((root / "harness/contracts.py").read_text())
    lines = ["## Contract field reference", "", "| Object | Required fields | Optional fields |", "|---|---|---|"]
    rows = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "mapping":
            required, label = map(ast.literal_eval, node.args[1:3])
            optional = ast.literal_eval(node.args[3]) if len(node.args) > 3 else []
            rows.append((label, required, optional))
    for label, required, optional in sorted(rows):
        cells = [", ".join(f"`{key}`" for key in sorted(keys)) or "None" for keys in (required, optional)]
        lines.append(f"| `{label}` | {cells[0]} | {cells[1]} |")
    types = next(
        node.value
        for node in tree.body
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "TYPES" for t in node.targets)
    )
    return [
        *lines,
        "",
        "Column types are " + ", ".join(f"`{value}`" for value in sorted(ast.literal_eval(types))) + ".",
    ]


def launcher_reference(root: Path) -> list[str]:
    """Read the launcher's top-level Watermark environment defaults."""
    pairs = re.findall(r"^\w+=\$\{(WATERMARK_\w+):-([^}\n]*)\}$", (root / "watermark").read_text(), re.MULTILINE)
    return [
        "## Launcher environment defaults",
        "",
        "| Variable | Default |",
        "|---|---|",
        *(f"| `{key}` | `{value}` |" for key, value in sorted(pairs)),
    ]


def update_references(root: Path, *, write: bool = False) -> list[dict[str, typing.Any]]:
    """Report stale guide sections or refresh just their delimited reference text."""
    issues = []
    for source, doc, render in [
        ("cli.py", "docs/operations.md", cli_reference),
        ("harness/contracts.py", "docs/contracts.md", contract_reference),
        ("watermark", "docs/setup.md", launcher_reference),
    ]:
        path = root / doc
        start, end = "<!-- watermark:interface:start -->", "<!-- watermark:interface:end -->"
        body = path.read_text() if path.is_file() else ""
        if not (root / source).is_file() and start not in body:
            continue
        message = f"Review {doc} for changes to {source}. Refresh its reference with .venv/bin/python -m harness.documentation_impact --write and stage the guide."
        if (
            body.count(start) != body.count(end)
            or body.count(start) > 1
            or (start in body and body.index(start) > body.index(end))
        ):
            issues.append(
                dict(
                    tool="documentation",
                    code="DOC_INTERFACE_MARKERS",
                    path=doc,
                    message=f"Repair the reference markers in {doc}.",
                )
            )
            continue
        try:
            block = "\n".join([start, *render(root), end]) if (root / source).is_file() else ""
        except (SyntaxError, ValueError, TypeError, AttributeError, IndexError, StopIteration) as exc:
            issues.append(
                dict(
                    tool="documentation",
                    code="DOC_INTERFACE_DECLARATION",
                    path=source,
                    message=f"Cannot derive the reference for {doc}. Check the declaration in {source} and adapt its reference reader if the declaration format changed. {exc}",
                )
            )
            continue
        if start in body:
            after = body[: body.index(start)] + block + body[body.index(end) + len(end) :]
        else:
            after = body.rstrip() + "\n\n" + block + "\n"
        if body != after:
            if write:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(after)
            else:
                issues.append(dict(tool="documentation", code="DOC_INTERFACE_DRIFT", path=doc, message=message))
    return issues


if __name__ == "__main__":
    options = argparse.ArgumentParser(description=__doc__)
    options.add_argument("--write", action="store_true")
    diagnostics = update_references(Path(__file__).resolve().parents[1], write=options.parse_args().write)
    for diagnostic in diagnostics:
        print(diagnostic["message"])
    raise SystemExit(bool(diagnostics))
