"""Prepare the optional equipment workspace and activate its verified scheduled release."""
import json
import os
from pathlib import Path

from cli import register
from controller.jobs import atomic
from environment.release import ROOT, capture, digest, publish


def prepare(data, example):
    """Seed missing example files and activate the verified release, preserving workspace edits."""
    manifest, source = capture(example / "contract.json", example, example / "input.csv")
    package = json.loads(manifest)
    name = package["pipeline"]
    workspace = data / "workspace"
    legacy = data / "release.json"
    if legacy.exists():
        # Upgrade the original demo only if its recorded input still matches.
        input_hash = digest(source)
        old = json.loads(legacy.read_text())
        if old != {"pipeline": name, "input": input_hash + ".csv", "sha256": input_hash}:
            raise ValueError("Existing Watermark release differs from the demo; preserve it and use a new Watermark instance")
        if digest((data / "inputs" / old["input"]).read_bytes()) != input_hash:
            raise ValueError("Existing Watermark input differs from the recorded release")

    register(workspace, name, example / "contract.json")
    for relative, content in package["files"].items():
        model = workspace / relative
        if relative.startswith("pipelines/") and not model.exists():
            model.parent.mkdir(parents=True, exist_ok=True)
            atomic(model, content)

    release_id = publish(data, "pipeline_delivery", manifest, source)
    print(f"Verified scheduled {name} release {release_id}.", flush=True)
    return release_id


if __name__ == "__main__":
    prepare(Path(os.environ["WATERMARK_DATA"]), ROOT / "examples/golden/equipment")
