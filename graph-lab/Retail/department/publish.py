"""Bootstrap synthetic Watermark products from a single DuckDB snapshot."""

from pathlib import Path
import os, subprocess, duckdb, yaml, json, sys


# Watermark rejects YAML aliases. Keep this setting local to the scaffold.
class PlainYaml(yaml.SafeDumper):
    def ignore_aliases(self, data: object) -> bool:
        return True


root = Path(__file__).resolve().parent
wm = Path((root.parent / "checkout.txt").read_text().strip()) / "watermark"


def tool(*args: str) -> None:
    p = subprocess.run([wm, *args], capture_output=True, text=True)
    with open("commands.jsonl", "a") as f:
        print(json.dumps([args, p.returncode, p.stdout, p.stderr]), file=f)
    print(*args, p.returncode, flush=True)
    if p.returncode:
        sys.exit((p.stderr + p.stdout)[-1200:])


def write(file: Path, obj: object) -> None:
    file.write_text(yaml.dump(obj, Dumper=PlainYaml, sort_keys=False))


def bootstrap(project: Path) -> None:
    """Use an isolated working directory for the CLI and restore it on failure."""
    project.mkdir(exist_ok=True)
    previous = Path.cwd()
    try:
        os.chdir(project)
        seed()
    finally:
        os.chdir(previous)


def seed() -> None:
    if not Path("watermark.yaml").exists():
        tool("init")
    if not Path("source.duckdb").exists():
        with duckdb.connect("source.duckdb") as db:
            db.execute((root / "seed.sql").read_text())
    with duckdb.connect("source.duckdb", read_only=True) as db:
        for (name,) in db.execute("show tables").fetchall():
            p = Path("pipelines") / name
            if (p / "published").exists():
                continue
            if not p.exists():
                tool("create", name, "--template", "equipment")
            scaffold(db, name, p)
            for action in ["build", "verify", "deploy", "run"]:
                tool(action, name)
            tool("verify", name, "--env", "local")
            (p / "published").touch()


def scaffold(db: duckdb.DuckDBPyConnection, name: str, p: Path) -> None:
    """Replace the CLI template with a line-preserving synthetic product."""
    # The known fixture has only string identifiers and integer measures.
    cols = {
        k: "VARCHAR" if t == "VARCHAR" else "BIGINT"
        for k, t, *_ in db.execute("describe " + name).fetchall()
    }
    key = next(iter(cols))
    meta = {
        k: dict(pii_basis="reviewed_non_identifying", description="Synthetic " + k) for k in cols
    }
    spec = yaml.safe_load((p / "pipeline.yaml").read_text())
    spec.update(
        intent=f"Keep distinct immutable {name} by {key}. Reject invalid identifiers.",
        governance=dict(owner=name + "-data", criticality="P3"),
        columns=cols,
        column_metadata=meta,
        key=[key],
        output=dict(columns=cols, key=[key], column_metadata=meta),
    )
    write(p / "pipeline.yaml", spec)
    # Verify both replay and rejection before the release can be deployed.
    a, b = map(list, db.execute("select * from " + name + " order by 1 limit 2").fetchall())
    write(
        p / "tests/examples.yaml",
        [
            dict(name="repeat", deliveries=[[a, b], [a]], expected=[a, b]),
            dict(name="single", deliveries=[[b]], expected=[b]),
        ],
    )
    write(
        p / "tests/rejections.yaml",
        [
            dict(
                name="invalid",
                baseline="repeat",
                delivery=[["INVALID"] + a[1:]],
                stage="trusted",
                check="invalid_key",
            )
        ],
    )
    (p / "refined/checks/positive_reading_count.sql").unlink(missing_ok=True)
    (p / "trusted/checks/negative_quantity.sql").unlink(missing_ok=True)
    (p / "trusted/checks/invalid_key.sql").write_text(
        f"-- Reject sentinel keys.\nSELECT *\nFROM trusted_{name}\nWHERE {key} = 'INVALID';\n"
    )
    fields = ",\n    ".join(cols)
    for layer, src in [("trusted", "raw"), ("refined", "trusted")]:
        (p / layer / "transform.sql").write_text(
            f"-- Preserve immutable records.\nSELECT DISTINCT\n    {fields}\nFROM {src}_{name};\n"
        )
    (p / "README.md").write_text("# " + name + "\n\n" + spec["intent"] + "\n")
    db.execute(f"copy (select * from {name} order by 1) to '{p}/input.csv' (header)")


if __name__ == "__main__":
    bootstrap(root / "project")
