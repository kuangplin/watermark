"""Check the reviewed fixture before reading data and again before publishing."""

from datetime import date
from pathlib import Path
from typing import Iterable
import hashlib, json, subprocess
from contracts import Model

ROOT = Path(__file__).resolve().parent
FILES = "model.yaml graph.py run.py contracts.py seed.sql cutoffs.json shapes.ttl versions.json gate.py query.rq".split()


def manifest() -> dict[str, str]:
    """Relative paths keep the reviewed hashes independent of the checkout."""
    paths = [ROOT / name for name in FILES] + sorted(ROOT.glob("project/pipelines/*/input.csv"))
    return {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}


def freshness(markers: dict[str, str], tables: Iterable[str], required: str) -> None:
    # Producers attest completeness even on days with no activity.
    for table in tables:
        if table not in markers or date.fromisoformat(markers[table]) < date.fromisoformat(
            required
        ):
            raise ValueError("Stale source " + table)


def verify(model: Model) -> None:
    subprocess.run(
        [
            "openssl",
            "dgst",
            "-sha256",
            "-verify",
            "reviewer.pem",
            "-signature",
            "approval.sig",
            "approved.json",
        ],
        cwd=ROOT,
        check=True,
    )
    if json.loads((ROOT / "approved.json").read_text()) != manifest():
        raise ValueError("Reapproval required")
    freshness(json.loads((ROOT / "cutoffs.json").read_text()), model["entities"], model["as_of"])
