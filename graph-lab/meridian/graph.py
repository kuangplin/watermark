"""Run one graph pattern over materialized RDF and Ontop, then compare the bindings."""

from __future__ import annotations

import csv
import json
import os
import re
import subprocess
import time
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from urllib.parse import quote

import duckdb
from rdflib import RDF, Graph, Literal, Namespace, Node, URIRef
from rdflib.query import ResultRow

from . import HERE, LAB
from .build import Record, json_file
from .runtime import Store, measure, read

EX = "https://watermark.example/meridian/"
RR = Namespace("http://www.w3.org/ns/r2rml#")
QUERY = (HERE / "retail.rq").read_text()
RUNTIME = LAB / "Watermark-Lab/runtime"
Bindings = list[dict[str, str]]


@lru_cache(maxsize=4)
def parse(text: str) -> Graph:
    """Read immutable graph text once. Callers never modify this shared graph."""
    return Graph().parse(data=text, format="turtle")


def metadata_query(store: Store, query: str, columns: list[str]) -> Record:
    """Render short local names for the two fixed metadata patterns."""
    graph = parse((store.folder / "metadata.ttl").read_text())
    rows = [
        [str(value).split("/")[-1] for value in row]
        for row in graph.query(query)
        if isinstance(row, ResultRow)
    ]
    return dict(sparql=query, columns=columns, rows=rows, triples=len(graph))


def impact(store: Store, product: str) -> Record:
    """Find the metrics whose compiled models read a particular product directly or indirectly."""
    if product not in store.catalog["products"]:
        raise ValueError("Unknown product")
    query = f"""PREFIX wm: <https://watermark.example/>
SELECT ?metric ?model ?owner WHERE {{
  ?metric a wm:Metric ; wm:dependsOn <{EX}product/{product}> ;
          wm:usesModel ?model ; wm:owner ?owner .
}} ORDER BY ?owner ?model ?metric"""
    return metadata_query(store, query, ["metric", "model", "owner"])


def lineage(store: Store, metric: str) -> Record:
    """Follow inferred upstream links to products and their owners using SPARQL."""
    if metric not in store.catalog["metrics"]:
        raise ValueError("Unknown metric")
    query = f"""PREFIX wm: <https://watermark.example/>
PREFIX prov: <http://www.w3.org/ns/prov#>
SELECT ?product ?owner ?run WHERE {{
  <{EX}metric/{metric}> wm:dependsOn ?product .
  ?product a wm:Product ; wm:owner ?owner ; prov:wasGeneratedBy ?run .
}} ORDER BY ?product"""
    info = metadata_query(store, query, ["product", "owner", "run"])
    if not info["rows"]:
        raise ValueError("No source evidence in the metadata graph")
    return info


def template(pattern: str, row: dict[str, Any]) -> URIRef:
    """Apply the compiler's single-column R2RML IRI templates."""
    return URIRef(re.sub(r"\{([a-z0-9_]+)\}", lambda match: quote(str(row[match[1]]), safe=""), pattern))


def materialize(db: duckdb.DuckDBPyConnection, text: str) -> Record:
    """Apply the emitted table, template, class and column subset. This is a teaching interpreter."""
    start = time.perf_counter()
    maps = parse(text)
    facts = Graph()
    variables: Record = {}
    for rule in maps.subjects(RDF.type, RR.TriplesMap):

        def required(node: Node, predicate: URIRef) -> Node:
            """Every generated mapping field must resolve to exactly one RDF object."""
            value = maps.value(node, predicate, any=False)
            if value is None:
                raise ValueError("Missing R2RML field")
            return value

        table = str(required(required(rule, RR.logicalTable), RR.tableName))
        if not re.fullmatch(r"refined_[a-z_]+", table):
            raise ValueError("Only published tables can be materialized")
        subject = required(rule, RR.subjectMap)
        pattern = str(required(subject, RR.template))
        kind = URIRef(str(required(subject, RR["class"])))
        data = db.execute(f'SELECT * FROM "{table}"')
        fields = [col[0] for col in data.description or []]
        rows = [dict(zip(fields, values)) for values in data.fetchall()]
        for row in rows:
            facts.add((template(pattern, row), RDF.type, kind))
        for part in maps.objects(rule, RR.predicateObjectMap):
            prop = URIRef(str(required(part, RR.predicate)))
            obj = required(part, RR.objectMap)
            column = maps.value(obj, RR.column)
            ref = "" if column else str(required(obj, RR.template))
            field = str(column) if column else ref.split("{")[1].split("}")[0]
            predicate = str(prop).split("/")[-1]
            for variable in re.findall(r"ex:" + predicate + r"\s+\?(\w+)", QUERY):
                variables[variable] = dict(
                    table=table, column=field, predicate=predicate, template=ref or pattern
                )
            for row in rows:
                value = Literal(row[field]) if column else template(ref, row)
                facts.add((template(pattern, row), prop, value))
    built = time.perf_counter()
    bindings = [
        {str(k): str(v) for k, v in row.asdict().items()}
        for row in facts.query(QUERY)
        if isinstance(row, ResultRow)
    ]
    elapsed = time.perf_counter() - built
    return dict(
        bindings=bindings,
        triples=len(facts),
        buildMs=round((built - start) * 1000, 3),
        queryMs=round(elapsed * 1000, 3),
        variables=variables,
    )


def virtual(store: Store) -> Record:
    """Read the actual Ontop reformulation. Exclude a transitivity axiom outside its QL subset."""
    if not store.live or not (RUNTIME / "ontop").exists():
        raise ValueError("Live Ontop requires the installed runtime and a published project")
    with TemporaryDirectory() as directory:
        folder = Path(directory)
        ttl = (store.folder / "metadata.ttl").read_text()
        (folder / "ontology.ttl").write_text(ttl.replace("wm:dependsOn a owl:TransitiveProperty .", ""))
        (folder / "db.properties").write_text(f"""jdbc.url=jdbc:duckdb:{store.warehouse.resolve()}
jdbc.driver=org.duckdb.DuckDBDriver
jdbc.property.duckdb.read_only=true
ontop.queryLogging=true
ontop.queryLogging.includeReformulatedQuery=true
""")
        jdk = next(RUNTIME.glob("jdk*/Contents/Home"), None)
        if jdk is None:
            raise ValueError("Install the local Java runtime")
        env = dict(
            os.environ, JAVA_HOME=str(jdk), ONTOP_LOG_CONFIG=str(LAB / "Retail/department/log.xml")
        )
        start = time.perf_counter()
        proc = subprocess.run(
            [
                RUNTIME / "ontop",
                "query",
                "-p",
                "db.properties",
                "-m",
                store.folder / "mapping.ttl",
                "-t",
                "ontology.ttl",
                "-q",
                HERE / "retail.rq",
                "-o",
                "rows.csv",
            ],
            cwd=folder,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        elapsed = round((time.perf_counter() - start) * 1000, 3)
        # A JDBC exception can still produce exit code zero. Keep the prior trace on failure.
        output = folder / "rows.csv"
        diagnostic = proc.stdout + "\n" + proc.stderr
        if "Could not set lock" in diagnostic:
            raise ValueError("Warehouse is busy. Finish the warehouse write and retry the graph query.")
        if proc.returncode or not output.exists() or not output.stat().st_size:
            raise ValueError("Ontop returned no usable CSV. " + diagnostic.strip()[:400])
        for line in proc.stdout.splitlines():
            if line.startswith("{") and "reformulatedQuery" in line:
                payload = json.loads(line)["payload"]
                plan = payload["reformulatedQuery"]
                with output.open() as file:
                    return dict(
                        id=payload["queryId"],
                        sql=plan[plan.index("SELECT ") :].strip(),
                        bindings=list(csv.DictReader(file)),
                        ms=elapsed,
                    )
    raise ValueError("Ontop did not record a reformulated query")


def totals(bindings: Bindings) -> dict[str, float]:
    """Deduplicate by identity before applying weights. A refund repeats for every allocation."""
    sales: dict[str, tuple[str, ...]] = {}
    shares: dict[str, tuple[str, str, int]] = {}
    credits: dict[str, tuple[str, int]] = {}
    for row in bindings:
        line = row["line"]
        sale = tuple(row[k] for k in ("sold", "tier", "gross", "discount", "category"))
        share = line, row["event"], int(row["weight"])
        if sales.setdefault(line, sale) != sale or shares.setdefault(row["allocation"], share) != share:
            raise ValueError("Conflicting sale or allocation")
        if row.get("refund"):
            credit = (line, int(row["amount"]))
            if credits.setdefault(row["refund"], credit) != credit:
                raise ValueError("Conflicting refund")
    cents: dict[str, int] = {}
    for key, (sold, tier, gross, discount, _) in sales.items():
        selected = [(e, w) for line, e, w in shares.values() if line == key]
        if sum(w for e, w in selected) != 100 or any(w <= 0 for e, w in selected):
            raise ValueError("Allocation weights must total 100 per sale")
        if tier == "Guest" or not "2026-11-30" <= sold <= "2026-12-06":
            continue
        net = int(gross) - int(discount) - sum(v for line, v in credits.values() if line == key)
        for event, weight in selected:
            cents[event] = cents.get(event, 0) + net * weight
    return {key: value / 100 for key, value in sorted(cents.items())}


def compare(store: Store, refresh: bool = False) -> Record:
    """Compare every binding, then compare the derived event totals with the certified SQL."""
    path = store.trace
    captured = virtual(store) if refresh else read(path)
    if not refresh and captured.get("revision") != store.revision:
        raise ValueError("This Ontop trace uses different releases")
    with store.db() as db:
        rdf = materialize(db, (store.folder / "mapping.ttl").read_text())
        dimensions = re.findall(r"\?(\w+)", QUERY.split("WHERE")[0])
        if not captured.get("bindings") or any(
            set(row) != set(dimensions) for row in captured["bindings"]
        ):
            raise ValueError("Missing or incomplete Ontop bindings")

        def normalized(rows: Bindings) -> list[list[str]]:
            """Treat absent OPTIONAL fields and empty CSV fields alike, preserving multiplicities."""
            return sorted([[row.get(k, "") for k in dimensions] for row in rows])

        if normalized(rdf["bindings"]) != normalized(captured["bindings"]):
            raise ValueError("Virtual and materialized bindings differ")
        sql = measure(
            db,
            store.catalog,
            "attributed_sales",
            ("event_name",),
            {"week_id": "W2", "audience": "Member"},
        )
        events = totals(captured["bindings"])
        if not events or dict(sql["rows"]) != events:
            raise ValueError("Graph and metric event totals differ")
        # Use DuckDB's native result for the plan only. Ontop constructs RDF bindings after SQL.
        plan = db.execute("EXPLAIN ANALYZE " + captured["sql"]).fetchall()[0][1]
        if refresh:
            captured["revision"] = store.revision
            json_file(path, captured)
    return dict(
        materialized=rdf,
        virtual=captured,
        plan=plan,
        events=events,
        sparql=QUERY,
        live=refresh,
        canRefresh=store.live and (RUNTIME / "ontop").exists(),
        metric=sql,
    )
