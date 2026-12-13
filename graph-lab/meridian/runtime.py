"""Read pinned reports or reproduce the same queries against an explicitly labelled sample."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from contextlib import closing, contextmanager
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterator

import duckdb

from . import BASE, HERE, HOME, MODEL, WAREHOUSE
from .build import Record, fingerprint, seed

SAMPLE = HERE / "sample"
ARTIFACTS = ("catalog.json", "mapping.ttl", "metadata.ttl", "shapes.ttl")


def inputs() -> str:
    """Changing any teaching input invalidates the evidence, including the graph query."""
    return fingerprint(
        [
            BASE,
            HERE / "legacy.sql",
            HERE / "finance.sql",
            HERE / "retail.rq",
            HERE / "golden.yaml",
            *MODEL.glob("*.sql"),
            *MODEL.glob("*.yaml"),
        ]
    )


def read(path: Path) -> Record:
    """Reject damaged or incorrectly shaped object files before using their contents."""
    data: object = json.loads(path.read_bytes())
    if not isinstance(data, dict):
        raise ValueError(f"Expected an object in {path.name}")
    return data


def connect(path: Path) -> duckdb.DuckDBPyConnection:
    """Forbid outside reads even when the workspace is running in sample mode."""
    return duckdb.connect(
        str(path), read_only=True, config={"enable_external_access": "false", "threads": "1"}
    )


def result(
    db: duckdb.DuckDBPyConnection, sql: str, params: list[str] | None = None, *, plan: bool = False
) -> Record:
    """Return the actual selected rows and optionally the matching physical DuckDB plan."""
    start = time.perf_counter()
    cur = db.execute(sql, params or [])
    columns = [col[0] for col in cur.description or []]
    rows = [[float(v) if isinstance(v, Decimal) else v for v in row] for row in cur.fetchall()]
    elapsed = round((time.perf_counter() - start) * 1000, 3)
    info = dict(sql=sql, params=params or [], columns=columns, rows=rows, ms=elapsed)
    if plan:
        info["plan"] = db.execute("EXPLAIN " + sql, params or []).fetchall()[0][1]
    return info


def hash_rows(db: duckdb.DuckDBPyConnection, products: dict[str, Any], prefix: str = "refined_") -> str:
    """Fingerprint all small tables in key order. Equal counts alone can miss edited dollars."""
    digest = hashlib.sha256()
    for name, p in sorted(products.items()):
        query = f'SELECT * FROM "{prefix}{name}" ORDER BY "{p["key"]}"'
        rows = db.execute(query).fetchall()
        digest.update(json.dumps([name, rows]).encode())
    return digest.hexdigest()


class Store:
    """Use the local deployment when present. Never fall back after a failed live check."""

    def __init__(self, root: Path = HOME, *, candidate: Record | None = None):
        self.root = root
        seed(root)
        # Only the compiler supplies a candidate. Readers always resolve the last selected pin.
        self.live = candidate is not None or (root / "current.json").is_file()
        if not self.live and (root / WAREHOUSE).exists():
            raise ValueError("Publication is incomplete. Finish python -m meridian build")
        self.evidence = root if self.live else SAMPLE
        self.pin = candidate if candidate is not None else read(self.evidence / "current.json")
        self.revision: str = self.pin["revision"]
        self.trace = root / f"ontop-{self.revision}.json" if self.live else SAMPLE / "ontop.json"
        self.folder = self.evidence / self.pin["folder"]
        if self.pin["inputs"] != inputs() or self.pin["artifacts"] != fingerprint(
            [self.folder / f for f in ARTIFACTS]
        ):
            raise ValueError("Model or evidence changed. Compile and check the package again")
        if not self.live and self.pin.get("capture") != fingerprint(
            [self.evidence / f for f in ("discovery.json", "products.json", "ontop.json")]
        ):
            raise ValueError("The recorded sample has changed")
        self.catalog = read(self.folder / "catalog.json")
        self.profile = read(self.evidence / "discovery.json")
        self.legacy = root / "legacy.duckdb"
        self.finance = root / "finance.duckdb"
        self.warehouse = root / WAREHOUSE if self.live else self.legacy
        self.mode = "Watermark releases" if self.live else "Sample replay"

    def release(self, name: str = "") -> Record:
        """Check active release IDs and independent verifier receipts before trusting report rows."""
        catalog = self.root / ".watermark/local/scheduled-releases.sqlite"
        with closing(sqlite3.connect(catalog.as_uri() + "?mode=ro", uri=True)) as db:
            sql = """SELECT a.dag,r.id,r.manifest,r.receipt FROM active a JOIN releases r ON r.id=a.release_id"""
            active = {dag: (key, body, proof) for dag, key, body, proof in db.execute(sql)}
        output: Record = {}
        for item, p in self.catalog["products"].items():
            entry = active.get(item + "_raw")
            if (
                not entry
                or entry[0] != p["release"]
                or hashlib.sha256(entry[1]).hexdigest() != p["release"]
            ):
                raise ValueError(f"Release changed for {item}. Review the new publication")
            receipt = json.loads(entry[2])
            if not receipt.get("passed") or receipt.get("release_id") != entry[0]:
                raise ValueError(f"No matching verifier receipt for {item}")
            if item == name:
                output = dict(proof=receipt, files=json.loads(entry[1])["files"])
        return output

    @contextmanager
    def db(self) -> Iterator[duckdb.DuckDBPyConnection]:
        """Pin the transaction to the same release runs and reviewed records."""
        with connect(self.warehouse) as db:
            db.begin()
            products = self.catalog["products"]
            if self.live:
                self.release()
                sql = """SELECT product, result FROM watermark_state.stages WHERE stage='refined'
                       QUALIFY row_number() OVER (PARTITION BY product ORDER BY generation DESC)=1"""
                reports = {name: json.loads(data) for name, data in db.execute(sql).fetchall()}
                markers = set(
                    db.execute(
                        "SELECT pipeline_id, run_id::VARCHAR, row_count FROM main.pipeline_publications"
                    ).fetchall()
                )
                for name, p in products.items():
                    r = reports.get(name, {})
                    if (
                        r.get("release_id") != p["release"]
                        or r.get("run") != p["run"]
                        or r.get("publication") != "committed"
                        or (name, p["run"], p["rows"]) not in markers
                    ):
                        raise ValueError(f"Unconfirmed publication for {name}. Rebuild before querying")
            else:
                for name in products:
                    db.execute(f'CREATE TEMP VIEW "refined_{name}" AS SELECT * FROM "{name}"')
            if hash_rows(db, products) != self.pin["rows"]:
                raise ValueError("Published values differ from the checked snapshot")
            yield db


def measure(
    db: duckdb.DuckDBPyConnection,
    catalog: Record,
    metric: str,
    groups: tuple[str, ...] = (),
    filters: dict[str, str] | None = None,
    *,
    plan: bool = False,
) -> Record:
    """Select from the native compiler output. The browser supplies no expressions or SQL."""
    m = catalog["metrics"].get(metric)
    if not m:
        raise ValueError("Unknown metric")
    model = catalog["models"][m["model"]]
    where = filters or {}
    if len(set(groups)) != len(groups) or not {*groups, *where} <= set(model["dimensions"]):
        raise ValueError(f"Unsupported breakdown for {metric}")
    columns = ", ".join(f'"{g}"' for g in groups)
    targets = [*(f'"{g}"' for g in groups), f'{m["expression"]} AS "{metric}"']
    sql = f"SELECT {', '.join(targets)}\nFROM (\n{model['sql']}\n) AS {m['model']}"
    if where:
        sql += "\nWHERE " + " AND ".join(f'"{k}" = ?' for k in where)
    if groups:
        sql += f"\nGROUP BY {columns}\nORDER BY {columns}"
    return result(db, sql, list(where.values()), plan=plan)
