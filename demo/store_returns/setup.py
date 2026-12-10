"""Install the hourly store returns example and its writable SQLite source."""

from __future__ import annotations

import os
from pathlib import Path

from demo.install import install
from demo.store_returns.seed import seed
from pipelines.common.release import current_releases, restore


def bootstrap(data: Path, example: Path) -> None:
    """Preserve the live source and already promoted release across restarts."""
    active = current_releases(data)
    if "store_returns_raw" not in active:
        source = data / "sources/store_returns.sqlite"
        source.parent.mkdir(parents=True, exist_ok=True)
        seed(source)
        install(data, example, "store_returns", None)
        active = current_releases(data)
    restore(data, active)


if __name__ == "__main__":
    bootstrap(Path(os.environ["WATERMARK_DATA"]), Path(__file__).resolve().parent)
