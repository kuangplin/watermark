"""Generate reviewable identity pipelines for small, explicitly synthetic DuckDB sources."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

from adapters.duckdb_analytics import connect, quote
from adapters.duckdb_snapshot import schema
from harness.contracts import identifier
from harness.metadata import yaml_text
from pipelines.common.product_layout import workspace_file


def adopt(root: Path, name: str, database: str, table: str, key: str, owner: str, synthetic: bool) -> dict:
    """Create a new author folder atomically. Never label arbitrary production data as reviewed."""
    if not synthetic:
        raise ValueError("Automatic examples require an explicitly synthetic source")
    if not owner.strip() or not database.endswith(".duckdb"):
        raise ValueError("Supply an owner and a project .duckdb file")
    for value in (name, table, key):
        identifier(value)
    target = workspace_file(root, f"pipelines/{name}/pipeline.yaml").parent
    if target.exists():
        raise ValueError("Product already exists. Review the existing folder")
    with connect(workspace_file(root, database), read_only=True) as db:
        db.begin()
        fields = schema(db, table)
        for col in fields:
            identifier(col)
        if fields.get(key) != "VARCHAR" or set(fields.values()) - {"VARCHAR", "BIGINT"}:
            raise ValueError("Adoption requires a string key and string or integer columns")
        count, unique = db.execute(
            f"SELECT count(*),count(distinct nullif(trim({quote(key)}),'')) FROM main.{quote(table)}"
        ).fetchall()[0]
        if count != unique or not count:
            raise ValueError("Choose a unique, populated key")

    def metadata() -> dict:
        """Create independent input and output maps so YAML serialization needs no aliases."""
        return {col: dict(description=f"Synthetic {col}", pii_basis="reviewed_non_identifying") for col in fields}

    spec = dict(
        version=2,
        id=name,
        intent=f"Keep one immutable {name} record per {key}. Reject reserved keys.",
        source=dict(kind="csv"),
        input=dict(duckdb=database, table=table),
        columns=fields,
        key=[key],
        column_metadata=metadata(),
        governance=dict(owner=owner, criticality="P3"),
        schedule=dict(cron="0 0 * * *", timezone="UTC"),
        output=dict(columns=fields.copy(), key=[key], column_metadata=metadata()),
    )

    def example(value: str) -> list:
        """Write synthetic examples independent of the actual delivery values."""
        return [value if col == key else "example" if kind == "VARCHAR" else 2 for col, kind in fields.items()]

    files = {
        "README.md": f"# {name}\n\n{spec['intent']}\n\nOwner {owner}. Review both transforms before deployment.\n",
        "pipeline.yaml": yaml_text(spec),
        "tests/examples.yaml": yaml_text(
            [
                dict(
                    name="replay",
                    deliveries=[[example("x"), example("y")], [example("x")]],
                    expected=[example("x"), example("y")],
                ),
                dict(name="single", deliveries=[[example("z")]], expected=[example("z")]),
            ]
        ),
        "tests/rejections.yaml": yaml_text(
            [
                dict(
                    name="invalid",
                    baseline="single",
                    delivery=[example("INVALID")],
                    stage="trusted",
                    check="invalid_key",
                )
            ]
        ),
        "trusted/checks/invalid_key.sql": f"-- Reject reserved keys.\nSELECT *\nFROM trusted_{name}\nWHERE {key} = 'INVALID';\n",
    }
    projection = ",\n    ".join(fields)
    for layer, prior in [("trusted", "raw"), ("refined", "trusted")]:
        files[f"{layer}/transform.sql"] = (
            f"-- Preserve immutable records.\nSELECT DISTINCT\n    {projection}\nFROM {prior}_{name};\n"
        )
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as folder:
        for relative, content in files.items():
            output = Path(folder) / relative
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(content)
        Path(folder).rename(target)
    return dict(product=name, files=sorted(files), key=key, owner=owner, table=table, rows=count)
