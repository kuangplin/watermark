"""Black-box test of a changed CSV, a changed model, and a rejected publication."""

from pathlib import Path
from tools import ENV, PROJECT, WM, HOME
import subprocess, json, shutil, tempfile
import duckdb


def cli(*args: str, fail: bool = False) -> dict[str, object]:
    p = subprocess.run([WM / "watermark", *args], cwd=root, env=ENV, text=True, capture_output=True)
    log.append(dict(args=args, exit=p.returncode, result=p.stderr or json.loads(p.stdout)))
    print(args, p.returncode, p.stderr[:180], flush=True)
    assert bool(p.returncode) == fail, p.stderr
    result = {} if fail else json.loads(p.stdout)
    if not isinstance(result, dict):
        raise ValueError("Expected object")
    return result


def append_event(key: str, value: int) -> None:
    with duckdb.connect(str(root / "source.duckdb")) as db:
        db.execute("INSERT INTO sales VALUES (?, 'Downtown','kettle',?)", [key, value])
        db.execute(
            "COPY (FROM sales ORDER BY event_id) TO ? (HEADER, FORMAT CSV)".replace(
                "?", "'" + str(root / "pipelines/sales/input.csv") + "'"
            )
        )
    cli("deploy", "sales")


with tempfile.TemporaryDirectory() as d:
    root = Path(d)
    log: list[dict[str, object]] = []
    cli("init")
    for part in ("pipelines", "semantic"):
        shutil.copytree(PROJECT / part, root / part)
    shutil.copy(PROJECT / "source.duckdb", root)
    cli("run", "sales")
    cli("semantic", "deploy", "sales_analytics", "--follow")
    query = ("semantic", "query", "sales_analytics", "--metric", "sold_units")
    assert cli(*query)["rows"] == [[270]]
    append_event("4", 7)
    cli("run", "sales")
    assert cli(*query)["rows"] == [[277]]
    sql = root / "pipelines/sales/refined/transform.sql"
    sql.write_text(sql.read_text().replace("Sum quantities", "Aggregate quantities"))
    cli("deploy", "sales")
    cli("run", "sales", fail=True)
    cli(*query, fail=True)
    cli("semantic", "deploy", "sales_analytics", "--follow")
    assert cli(*query)["rows"] == [[277]]
    append_event("5", -1)
    cli("run", "sales", fail=True)
    cli(*query, fail=True)
    products = cli("semantic", "catalog")["products"]
    assert isinstance(products, dict) and products["sales_analytics"]["status"] != "confirmed"
    (HOME / "change-evidence.json").write_text(json.dumps(log, indent=2))
