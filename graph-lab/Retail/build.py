"""Create three Watermark products in a new project using public commands only."""

from typing import Iterable
import json, os, subprocess, sys, time
from pathlib import Path
import duckdb, yaml

PROJECT = Path(sys.argv[1]).resolve()
PROJECT.mkdir(parents=True, exist_ok=True)
os.chdir(PROJECT)
products = {
    "sales": ("sold_units", [100, 50, 80, 40]),
    "returns": ("returned_units", [12, 8, 15, 5]),
    "inventory": ("on_hand_units", [25, 14, 17, 9]),
}


def tool(*args: str) -> dict[str, object]:
    start = time.monotonic()
    proc = subprocess.run(["watermark", *args], capture_output=True, text=True)
    log = dict(
        args=args,
        seconds=round(time.monotonic() - start, 2),
        exit=proc.returncode,
        result=json.loads(proc.stdout) if not proc.returncode else proc.stderr,
    )
    with open("tool_calls.jsonl", "a") as f:
        print(json.dumps(log), file=f)
    print(" ".join(args), log["exit"], flush=True)
    if proc.returncode:
        raise RuntimeError(proc.stderr)
    result = log["result"]
    if not isinstance(result, dict):
        raise ValueError("Expected CLI object")
    return result


def save(path: Path, data: object) -> None:
    path.write_text(yaml.safe_dump(data, sort_keys=False))


def seed() -> None:
    if Path("watermark.yaml").exists():
        raise SystemExit("Choose a fresh folder")
    tool("init")
    with duckdb.connect("source.duckdb") as db:
        for name, (metric, units) in products.items():
            tool("create", name, "--template", "equipment")
            p = Path("pipelines") / name
            db.execute(
                f"CREATE TABLE {name}(event_id VARCHAR, store VARCHAR, product VARCHAR, quantity BIGINT)"
            )
            db.executemany(
                f"INSERT INTO {name} VALUES (?,?,?,?)",
                [
                    (str(i), s, item, n)
                    for i, (s, item, n) in enumerate(
                        zip(
                            ["Downtown"] * 2 + ["Uptown"] * 2,
                            ["kettle", "toaster"] * 2,
                            units,
                        )
                    )
                ],
            )
            db.execute(
                f"COPY (SELECT * FROM {name} ORDER BY event_id) TO '{p}/input.csv' (HEADER, FORMAT CSV)"
            )
            spec = yaml.safe_load((p / "pipeline.yaml").read_text())
            cols = dict(
                event_id="VARCHAR",
                store="VARCHAR",
                product="VARCHAR",
                quantity="BIGINT",
            )
            out = dict(store="VARCHAR", product="VARCHAR", total_units="BIGINT")

            def meta(keys: Iterable[str]) -> dict[str, dict[str, str]]:
                return {
                    k: dict(
                        pii_basis="reviewed_non_identifying",
                        description="Synthetic retail " + k,
                    )
                    for k in keys
                }

            spec.update(
                intent=f"Sum immutable {metric} facts once per event_id and group by store and product. Reject negative quantities.",
                governance=dict(owner=name + "-data", criticality="P3"),
                columns=cols,
                column_metadata=meta(cols),
                key=["event_id"],
                output=dict(columns=out, key=["store", "product"], column_metadata=meta(out)),
            )
            save(p / "pipeline.yaml", spec)
            save(
                p / "tests/examples.yaml",
                [
                    dict(
                        name="repeat",
                        deliveries=[
                            [
                                ["a", "East", "cup", 3],
                                ["b", "East", "cup", 2],
                                ["c", "West", "cup", 1],
                            ],
                            [["a", "East", "cup", 3]],
                        ],
                        expected=[["East", "cup", 5], ["West", "cup", 1]],
                    ),
                    dict(
                        name="zeros",
                        deliveries=[[["d", "East", "pan", 0]]],
                        expected=[["East", "pan", 0]],
                    ),
                ],
            )
            save(
                p / "tests/rejections.yaml",
                [
                    dict(
                        name="negative units",
                        baseline="repeat",
                        delivery=[["e", "East", "cup", -1]],
                        stage="trusted",
                        check="negative_quantity",
                    )
                ],
            )
            (p / "refined/checks/positive_reading_count.sql").unlink()
            (p / "trusted/checks/negative_quantity.sql").write_text(f"""-- Reject negative quantities.
SELECT *
FROM trusted_{name}
WHERE quantity < 0;
""")
            (p / "trusted/transform.sql").write_text(f"""-- Keep one copy of each immutable event.
SELECT DISTINCT
    event_id,
    store,
    product,
    quantity
FROM raw_{name};
""")
            (p / "refined/transform.sql").write_text(f"""-- Sum quantities per store and product.
SELECT
    store,
    product,
    CAST(SUM(quantity) AS BIGINT) AS total_units
FROM trusted_{name}
GROUP BY store, product;
""")
            (p / "README.md").write_text("# " + name + "\n\n" + spec["intent"] + "\n")
            tool("semantic", "create", name + "_analytics", "--from", name)
            file = Path("semantic") / (name + "_analytics") / "product.yaml"
            model = yaml.safe_load(file.read_text())
            model.update(
                concepts={"store": "store", "product": "product"},
                metric=metric,
                owner=name + "-operations",
            )
            save(file, model)


def publish() -> None:
    for name in products:
        for action in ["build", "verify", "deploy", "run"]:
            tool(action, name)
        tool("verify", name, "--env", "local")


def activate() -> None:
    for name in products:
        for action in ["build", "verify", "deploy"]:
            tool(
                "semantic",
                action,
                name + "_analytics",
                *(["--follow"] if action == "deploy" else []),
            )
        result = tool(
            "semantic",
            "query",
            name + "_analytics",
            "--metric",
            products[name][0],
            "--group-by",
            "store",
        )
        assert (
            result["rows"]
            == {
                "sales": [["Downtown", 150], ["Uptown", 120]],
                "returns": [["Downtown", 20], ["Uptown", 20]],
                "inventory": [["Downtown", 39], ["Uptown", 26]],
            }[name]
        )
    registered = tool("semantic", "catalog")["products"]
    assert isinstance(registered, dict) and len(registered) == 3


if __name__ == "__main__":
    for step in sys.argv[2:] or ["seed", "publish", "activate"]:
        {"seed": seed, "publish": publish, "activate": activate}[step]()
