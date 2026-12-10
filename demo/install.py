"""Install worked examples into the scheduled workspace."""

from __future__ import annotations

import json
from pathlib import Path

from cli import register
from controller.jobs import atomic
from pipelines.common.product_layout import workspace_file
from pipelines.common.release import capture, product_paths, publish


def install(data: Path, example: Path, name: str, source: Path | None) -> str:
    """Register one authored example and promote its independently verified package."""
    approved = example / "contracts" / name / "contract.yaml"
    manifest, source_bytes = capture(approved, example, source)
    package = json.loads(manifest)
    workspace, _ = product_paths(data)
    for relative, content in package["files"].items():
        if relative.startswith("pipelines/"):
            target = workspace_file(workspace.resolve(), relative)
            if not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                atomic(target, content)
    register(workspace, name, approved)

    release_id = publish(data, name + "_raw", manifest, source_bytes)
    print(f"Verified scheduled {name} release {release_id}.", flush=True)
    return release_id
