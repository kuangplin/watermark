"""Validate linked directory inventories against the working tree or exported Git index."""

from __future__ import annotations

import re
import typing
from collections import defaultdict
from pathlib import Path
from urllib.parse import unquote

HEAD = re.compile(r"^## (?:Directory map|File map)\s*$")
ROW = re.compile(r"^\s*\|\s*\[[^\]]+\]\(([^)]+)\)\s*\|\s*(.*?)\s*\|\s*$")


def check_maps(root: Path, paths: typing.Iterable[Path]) -> list[dict[str, typing.Any]]:
    """Require one described link per maintained entry in the supplied snapshot."""
    expected = defaultdict(set)
    for path in paths:
        if path.is_relative_to("docs/plans"):
            continue
        owner = path.parent
        if owner.name == "checks" and owner.parent.parent.name in {"raw", "trusted", "refined"}:
            owner = owner.parent
        if path.parts[:2] == ("watermark_console", "assets") and path.parts[2:3] in {("markdown-it",), ("mermaid",)}:
            owner = Path("watermark_console/assets")
            path = owner / path.parts[2]
        if path.name != "README.md":
            expected[owner].add(path.relative_to(owner).as_posix())
        else:
            expected[owner]
        for parent in owner.parents:
            expected[parent].add(owner.relative_to(parent).parts[0])
    issues = []
    for folder, entries in sorted(expected.items()):
        guide = folder / "README.md"

        def issue(code: str, message: str, line: int = 1) -> None:
            """Attach a file-map problem to the owning README."""
            issues.append(dict(tool="watermark", code=code, path=str(guide), line=line, column=1, message=message))

        if not (root / guide).is_file():
            issue("README_MISSING", "Add a README with a linked directory map.")
            continue
        active = False
        links = {}
        for line, text in enumerate((root / guide).read_text().splitlines(), 1):
            if text.startswith("## "):
                active = bool(HEAD.fullmatch(text))
            match = ROW.fullmatch(text) if active else None
            if match:
                target = unquote(match[1]).removeprefix("./").rstrip("/")
                links[target] = line
                if not match[2].strip():
                    issue("README_PURPOSE", f"Describe the purpose of {target}.", line)
        for missing in sorted(entries - links.keys()):
            issue("README_MISSING_ENTRY", f"Add a linked map entry describing {missing}.")
        for stale in sorted(links.keys() - entries):
            if guide == Path("docs/README.md") and stale == "plans":
                continue
            issue("README_STALE_ENTRY", f"Remove or correct the entry for {stale}.", links[stale])
    return issues
