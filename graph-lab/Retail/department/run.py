"""Publish a reconciled, replayable execution trace under a single writer lock."""

import csv, duckdb, fcntl, json, os, subprocess, tempfile
from contracts import Release, Report, Virtual, Trace, trace_schema
from gate import verify
from datetime import date, timedelta
from graph import ROOT, M, entities, dims, compile_graph, sql, sparql
from pathlib import Path

project = ROOT / "project"
warehouse = project / ".watermark/local/products/warehouse.duckdb"
runtime = ROOT.parents[1] / "Watermark-Lab/runtime"
wm = Path((ROOT.parent / "checkout.txt").read_text().strip()) / "watermark"


def status() -> dict[str, Release]:
    result: dict[str, Release] = {}
    for t in entities:
        s = json.loads(
            subprocess.check_output([wm, "status", t, "--json"], cwd=project, timeout=30)
        )
        r = s["report"]
        # A previous successful report can remain after a release changes.
        if (
            not s["active"]
            or s["active"] != r["release_id"]
            or r["publication"] != "committed"
            or s["governance"]["contains_pii"] is not False
        ):
            raise ValueError("Ineligible release " + t)
        result[t] = Release(run=r["run"], release=s["active"], rows=r["row_count"])
    return result


def virtual(mapping: str, ontology: str, folder: Path) -> Virtual:
    """Keep JDBC settings and Ontop outputs private to one execution."""
    (folder / "ontology.ttl").write_text(ontology)
    (folder / "graph.ttl").write_text(mapping)
    (folder / "query.rq").write_text(sparql)
    (folder / "db.properties").write_text(f"""jdbc.url=jdbc:duckdb:{warehouse}
jdbc.driver=org.duckdb.DuckDBDriver
ontop.queryLogging=true
ontop.queryLogging.includeReformulatedQuery=true
""")
    env = dict(
        os.environ,
        JAVA_HOME=str(next(runtime.glob("jdk*/Contents/Home"))),
        ONTOP_LOG_CONFIG=str(ROOT / "log.xml"),
    )
    p = subprocess.run(
        [
            runtime / "ontop",
            *"query -p db.properties -m graph.ttl -t ontology.ttl -q query.rq -o rows.csv".split(),
        ],
        cwd=folder,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    if p.returncode:
        raise RuntimeError((p.stdout + p.stderr)[-1600:])
    # Take the native plan from Ontop itself. Never substitute the metric SQL.
    for line in p.stdout.splitlines():
        if line.startswith("{") and "reformulatedQuery" in line:
            payload = json.loads(line)["payload"]
            plan = payload["reformulatedQuery"]
            with (folder / "rows.csv").open() as rows:
                return Virtual(
                    sparql=sparql,
                    queryId=payload["queryId"],
                    native=plan[plan.index("SELECT ") :],
                    bindings=list(csv.DictReader(rows)),
                )
    raise ValueError("Ontop did not return a native plan")


def reconcile(bindings: list[dict[str, str]], results: dict[str, Report]) -> int:
    """Use independent arithmetic so an incorrect formula cannot verify itself."""
    sales: dict[str, dict[str, str]] = {}
    refunds: dict[str, tuple[str, int]] = {}
    for row in bindings:
        if not M["week_start"] <= row["sold"] <= M["as_of"]:
            continue
        # OPTIONAL expands one sale into one row per refund. Only credit fields may vary.
        key = row["line"]
        sale = {k: v for k, v in row.items() if k not in ("refund", "posted", "amount")}
        if sales.setdefault(key, sale) != sale:
            raise ValueError("Conflicting sale " + key)
        refund = row["refund"]
        if refund and row["posted"] <= M["as_of"]:
            if refund in refunds:
                raise ValueError("Duplicate refund " + refund)
            refunds[refund] = (key, int(row["amount"]))

    if not sales or set(results) != {"Total", *dims}:
        raise ValueError("Empty cohort or incomplete reports")
    for dim, report in results.items():
        groups: dict[str, list[str]] = {}
        for key, sale in sales.items():
            day = date.fromisoformat(sale["sold"])
            group = {
                "Total": "Total",
                "Department": sale["category"],
                "Week": str(day - timedelta(days=day.weekday())),
            }.get(dim, sale.get(dim.lower(), ""))
            groups.setdefault(group, []).append(key)
        rows = report["rows"]
        if len(rows) != len(groups) or set(groups) != {r[0] for r in rows}:
            raise ValueError("Invalid groups for " + dim)
        for label, *values in rows:
            if not isinstance(label, str):
                raise ValueError(dim)
            keys = groups[label]
            gross, discount, units = [
                sum(int(sales[k][f]) for k in keys) for f in ("gross", "discount", "units")
            ]
            credit = sum(v for k, v in refunds.values() if k in keys)
            orders, people = [len({sales[k][f] for k in keys}) for f in ("receipt", "customer")]
            net = gross - discount - credit
            expected = {
                "Gross sales": gross,
                "Discounts": discount,
                "Returns": credit,
                "Net sales": net,
                "Units sold": units,
                "Transactions": orders,
                "Shoppers": people,
                "Average order value": net / orders,
                "Refund rate": credit / gross if gross else None,
            }
            if values != [expected[name] for name in M["metrics"]]:
                raise ValueError(f"Metric mismatch for {dim} / {label}")
    return len(sales)


def check_dates(db: duckdb.DuckDBPyConnection, joins: str) -> None:
    """Reject impossible dates before any rows can disappear through a filter."""
    if db.execute(f"""SELECT 1 FROM refined_purchases {joins}
            WHERE sold::date NOT BETWEEN starts::date AND ends::date LIMIT 1""").fetchone():
        raise ValueError("Campaign outside event")
    if db.execute("""SELECT 1 FROM refined_refunds JOIN refined_purchases USING(line_id)
            JOIN refined_receipts USING(receipt_id) WHERE posted::date < sold::date LIMIT 1""").fetchone():
        raise ValueError("Early refund")


def warehouse_reports(releases: dict[str, Release]) -> tuple[str, str, dict[str, Report]]:
    """Pin the published runs, compare each delivery in both directions and aggregate."""
    if {t: v["release"] for t, v in releases.items()} != json.loads(
        (ROOT / "versions.json").read_text()
    ):
        raise ValueError("Unapproved release")
    with duckdb.connect(str(warehouse), read_only=True) as db:
        for t, r in releases.items():
            if not db.execute(
                "select count(*) from pipeline_publications where pipeline_id=? and run_id=?",
                [t, r["run"]],
            ).fetchall()[0][0]:
                raise ValueError("Missing publication " + t)
            delivery = str(project / "pipelines" / t / "input.csv")
            # EXCEPT ALL preserves duplicate counts. Test both missing and extra rows.
            for left, right in [
                (f"refined_{t}", "read_csv_auto(?)"),
                ("read_csv_auto(?)", f"refined_{t}"),
            ]:
                if db.execute(
                    f"select * from {left} except all select * from {right}", [delivery]
                ).fetchone():
                    raise ValueError("Delivery mismatch " + t)
        mapping, ontology, joins = compile_graph(db, releases)
        check_dates(db, joins)
        results: dict[str, Report] = {}
        for d in ["", *dims]:
            query = sql(d, joins)
            results[d or "Total"] = Report(
                sql=query, rows=[list(r) for r in db.execute(query).fetchall()]
            )
    return mapping, ontology, results


def build() -> Trace:
    """Release the Python DuckDB connection before Ontop opens the same file."""
    verify(M)
    releases = status()
    mapping, ontology, results = warehouse_reports(releases)
    with tempfile.TemporaryDirectory() as tmp:
        trace = virtual(mapping, ontology, Path(tmp))
    verify(M)
    count = reconcile(trace["bindings"], results)
    # Ontop and Python use separate connections. Discard a mixed run.
    if status() != releases:
        raise ValueError("Source changed")
    return trace_schema.validate_python(
        dict(
            **trace,
            lines=count,
            releases=releases,
            ontology=ontology,
            mapping=mapping,
            model=M,
            results=results,
        )
    )


if __name__ == "__main__":
    with (ROOT / ".writer").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        data = build()
        history = ROOT / "history"
        history.mkdir(exist_ok=True)
        stage = ROOT / ".pending"
        stage.write_text(json.dumps(data, indent=2))
        (history / (data["queryId"] + ".json")).write_bytes(stage.read_bytes())
        # The rename is the publication boundary. A crash before it preserves the old trace.
        stage.replace(ROOT / "trace.json")
        print(data["queryId"], data["results"]["Total"]["rows"])
