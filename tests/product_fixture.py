"""Build a canonical product workspace for tests with domain-specific contracts."""

from __future__ import annotations

import typing
from pathlib import Path

from harness.metadata import yaml_text
from pipelines.common.product_layout import generated_files


def write_product(root: Path, contract: typing.Any) -> None:
    """Materialize canonical layer files for the supplied test contract."""
    files = generated_files(contract)
    files[f"contracts/{contract['id']}/contract.yaml"] = yaml_text(contract)
    for relative, content in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
