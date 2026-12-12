"""Restore a project scheduler from verified packages without installing demos."""

import os
from pathlib import Path

from pipelines.common import release


def restore_project(data):
    """Rebuild discovery files and the source browser from the active catalog."""
    active = release.current_releases(data)
    if not active:
        raise ValueError("Deploy a pipeline before starting the project scheduler")
    workspace, _ = release.product_paths(data)
    release.restore(data, active)
    for manifest in active.values():
        release.materialize(workspace, manifest)


if __name__ == "__main__":
    restore_project(Path(os.environ["WATERMARK_DATA"]))
