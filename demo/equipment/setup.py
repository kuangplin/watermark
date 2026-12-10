"""Install the equipment demonstration in the local workspace."""

from __future__ import annotations

import os
from pathlib import Path

from demo.install import install
from pipelines.common.release import current_releases, restore


def prepare(data: Path, example: Path) -> str:
    """Seed the worked example and activate its verified release."""
    return install(data, example, "equipment", example / "input.csv")


def bootstrap(data: Path, example: Path) -> None:
    """Ensure the equipment release exists and restore verified product DAGs."""
    if not (data / "products").exists() and (data / "warehouse.duckdb").exists():
        raise ValueError(
            "An existing warehouse is outside the products directory. "
            "Back up the volume and follow the storage instructions in docs/setup.md."
        )
    active = current_releases(data)
    if "equipment_raw" not in active:
        prepare(data, example)
        active = current_releases(data)
    restore(data, active)


if __name__ == "__main__":
    bootstrap(Path(os.environ["WATERMARK_DATA"]), Path(__file__).resolve().parent)
