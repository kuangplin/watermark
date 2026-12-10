"""Build linked authoring guides for the raw, trusted and refined product directories."""

from __future__ import annotations

import typing
from pathlib import Path
from urllib.parse import quote

from pipelines.common.product_layout import STAGES, workspace_file

LAYER_PURPOSE = {
    "raw": "Capture a delivery and validate its source rows before handing it to trusted.",
    "trusted": "Resolve source records to the product's agreed identity before handing them to refined.",
    "refined": "Produce the analyst-facing result from the checked trusted snapshot.",
}
ROLES = {
    "dag.py": "Airflow entry point for this layer's scheduled or upstream-triggered task.",
    "layer.yaml": "Layer configuration, including its input, output, schema and named quality checks.",
    "ddl.sql": "Defines the output table columns and types.",
    "transform.sql": "Computes the proposed rows for this layer.",
    "checks.sql": "Factory-generated check for required fields and layer constraints.",
    ".gitkeep": "Keeps the optional checks directory in a fresh checkout.",
}
BEGIN = "<!-- watermark:file-map -->"
END = "<!-- /watermark:file-map -->"


def render_map(prior: str, column: str, rows: typing.Iterable[str]) -> str:
    """Refresh the marked table and preserve author text on either side."""
    block = "\n".join([BEGIN, "## File map", "", f"| {column} | Purpose |", "|---|---|", *rows, "", END])
    before, start, rest = prior.partition(BEGIN)
    _, end, after = rest.partition(END)
    if start and end:
        return before + block + after
    return prior.rstrip() + "\n\n" + block + "\n"


def guides(root: Path, contract: dict[str, typing.Any]) -> dict[str, str]:
    """Return changed guides while preserving author notes outside the managed file table."""
    root = Path(root).resolve()
    name = contract["id"]
    changes = {}
    contracts = root / "contracts"
    pipelines = root / "pipelines"
    directories = [
        root,
        contracts,
        contracts / name,
        pipelines,
        pipelines / "manifests",
        *(pipelines / stage for stage in STAGES),
    ]
    for folder in directories:
        path = workspace_file(root, (folder / "README.md").relative_to(root))
        if path.exists() and BEGIN not in path.read_text():
            continue
        entries = sorted(
            p for p in folder.iterdir() if p.name != "README.md" and not p.name.startswith(".") and not p.is_symlink()
        )
        rows = []
        for entry in entries:
            if folder == root:
                description = {
                    "pipelines": "Layer definitions and product manifests.",
                    "contracts": "Approved product contracts.",
                }.get(entry.name, "Workspace resource.")
            elif folder == pipelines:
                description = LAYER_PURPOSE.get(entry.name, "Links each product to its layer definitions.")
            elif folder.name == "manifests":
                description = f"Connects the three verified layers of {entry.stem}."
            elif folder.name in STAGES:
                description = f"{folder.name.title()} implementation for {entry.name}."
            elif entry.is_dir():
                description = f"Approved contract and acceptance examples for {entry.name}."
            else:
                description = "Defines the source, keys, output grain and expected results."
            rows.append(f"| [{entry.name}]({quote(entry.name)}) | {description} |")
        old = (
            path.read_text()
            if path.exists()
            else (
                f"# {name} contract\n"
                if folder == contracts / name
                else f"# {folder.name.title() if folder != root else 'Product workspace'}\n"
            )
        )
        new = render_map(old, "Entry", rows)
        if old != new:
            changes[str(path.relative_to(root))] = new
    for stage in STAGES:
        parent = Path("pipelines") / stage
        folder = parent / name
        guide = workspace_file(root, folder / "README.md")
        grain = contract["output"]["key"] if stage == "refined" else contract["key"]
        meaning = LAYER_PURPOSE[stage]
        if stage != "raw":
            meaning += " Output key: " + ", ".join(f"`{col}`" for col in grain) + "."
        prior = guide.read_text() if guide.exists() else f"# {name} · {stage}\n\n{meaning}\n"
        rows = []
        for file in sorted(guide.parent.rglob("*")):
            if file == guide or file.is_symlink() or "__pycache__" in file.parts or not file.is_file():
                continue
            rel = file.relative_to(guide.parent).as_posix()
            purpose = ROLES.get(file.name, "Supporting product file.")
            if file.suffix == ".sql":
                with file.open() as stream:
                    header = stream.readline().strip()
                if header.startswith("--"):
                    purpose = header[2:].strip().replace("|", "\\|")
            rows.append(f"| [{rel}]({quote(rel)}) | {purpose} |")
        text = render_map(prior, "File", rows)
        if not guide.exists() or prior != text:
            changes[str(folder / "README.md")] = text
    return changes
