"""Read-only local teaching lab. The only SQL fragments come from trusted files."""

import re
from typing_extensions import TypedDict, NotRequired
from rdflib.query import ResultRow
from pydantic import TypeAdapter
from pathlib import Path
from uuid import uuid4
import duckdb
import yaml
from rdflib import Graph, Namespace, URIRef, Literal, RDF
from rdflib.namespace import PROV
from owlrl import DeductiveClosure, OWLRL_Semantics
from pyshacl import validate

db = duckdb.connect()
db.execute(Path("seed.sql").read_text())
model = yaml.safe_load(Path("metrics.yml").read_text())
L = Namespace("https://lab.example/")
RR = Namespace("http://www.w3.org/ns/r2rml#")
graph = Graph().parse("retail.ttl")
mapping = Graph().parse("mapping.ttl")
shapes = Graph().parse("shapes.ttl")


def materialize_customers() -> None:
    """R2RML subset for one logical table, template and literal object map."""
    m = L.Customers
    table = mapping.value(mapping.value(m, RR.logicalTable), RR.tableName)
    subject = mapping.value(m, RR.subjectMap)
    pair = mapping.value(m, RR.predicateObjectMap)
    column = mapping.value(mapping.value(pair, RR.objectMap), RR.column)
    cls = mapping.value(subject, RR["class"])
    predicate = mapping.value(pair, RR.predicate)
    if cls is None or predicate is None:
        raise ValueError("Customer mapping requires a class and predicate")
    result = db.execute(f'SELECT * FROM "{table}"')
    for values in result.fetchall():
        row = dict(zip([c[0] for c in result.description or []], values))
        iri = URIRef(str(mapping.value(subject, RR.template)).format(**row))
        graph.add((iri, RDF.type, cls))
        graph.add((iri, predicate, Literal(row[str(column)])))


materialize_customers()
explicit = set(graph)
DeductiveClosure(OWLRL_Semantics).expand(graph)
conforms, _, report = validate(graph, shacl_graph=shapes)
broken = Graph()
broken += graph
broken.add((L.order5002, RDF.type, L.Order))
failure = validate(broken, shacl_graph=shapes)[2]
prefix = """PREFIX : <https://lab.example/>
PREFIX prov: <http://www.w3.org/ns/prov#>
"""
resolve = (
    prefix
    + """SELECT ?alias ?metric ?formula ?owner ?version ?source ?grain ?dim ?key ?calendar ?cardinality
WHERE {
 ?metric a :Metric ; :alias ?alias ; :formula ?formula ; :model ?model .
 ?model :owner ?owner ; :version ?version ; :status "certified" ;
        :dimension ?dim ; prov:wasDerivedFrom ?source .
 ?source :grain ?grain ; :joins ?calendar ; :key ?key ; :cardinality ?cardinality .
}"""
)


class Binding(TypedDict):
    alias: str
    metric: str
    formula: str
    owner: str
    version: str
    source: str
    grain: str
    key: str
    calendar: str
    cardinality: str
    dimensions: list[str]


class Answer(TypedDict):
    question: str
    state: str
    message: NotRequired[str]
    stale: bool
    steps: list[dict[str, object]]


# Validate the SELECT projection once, before resolving user questions.
binding_schema = TypeAdapter(Binding)
catalog: dict[str, Binding] = {}
for row in graph.query(resolve):
    if not isinstance(row, ResultRow):
        raise ValueError("Expected a SPARQL SELECT result")
    data = {k: str(v).replace(str(L), "") for k, v in row.asdict().items()}
    dim = data.pop("dim")
    entry = catalog.setdefault(data["alias"], binding_schema.validate_python(dict(data, dimensions=[])))
    entry["dimensions"].append(dim)
    entry["dimensions"].sort()

# Fixed templates deliberately reject unrecognized qualifiers.
aliases = "|".join(map(re.escape, catalog))
grammar = re.compile(
    rf"(?:(?:why did|what were|what was|show|compare|how did) )?"
    rf"(?:(online|store) )?({aliases})(?: (?:decline|perform))?"
    r"(?: in (east|west))?(?: by (\w+))? (last week|last two fiscal weeks)"
    r"(?: by (\w+))?"
)
labels = dict(
    NetSales="Net sales",
    GrossSales="Gross sales",
    Discounts="Discounts",
    Returns="Returns",
    Lines="Line count",
)


def answer(question: str, stale: bool = False) -> Answer:
    q = question.lower().strip().rstrip("?.")
    out = Answer(question=question, state="Unsupported", steps=[], stale=stale)

    def stop(reason: str, state: str = "Unsupported") -> Answer:
        out["state"] = state
        out["message"] = reason
        return out

    if re.search(r"customer|email|phone|address", q):
        return stop("The analytics role cannot request individual customer data.")
    if re.search(r"recently|^(?:show )?(?:online )?(?:sales|revenue)(?: last week)?$", q):
        return stop("Specify gross or net sales and a reporting period such as last week.", "Ambiguous")
    match = grammar.fullmatch(q)
    if not match:
        return stop("Outside the local grammar. Try “Online net sales last week by region”.")
    channel, alias, region, before, _, after = match.groups()
    if before and after:
        return stop("Choose one breakdown.", "Ambiguous")
    dim = before or after or "category"
    filters = {k: v.title() for k, v in [("channel", channel), ("region", region)] if v}
    steps = out["steps"]
    steps.append(
        dict(
            term=alias,
            filters=filters,
            group_by=dim,
            period="last completed fiscal week",
            comparison="previous fiscal week",
        )
    )
    ctx = catalog[alias]
    steps.append(dict(binding=ctx, sparql=resolve))
    if not conforms:
        return stop(report)
    if dim not in ctx["dimensions"] or dim not in model["dimensions"]:
        return stop(f"{dim} is not an approved dimension. Choose " + ", ".join(ctx["dimensions"]))
    source, key, cal = ctx["source"], ctx["key"], ctx["calendar"]
    if (source, ctx["grain"], key, cal, ctx["cardinality"]) != (
        model["source"],
        model["grain"],
        "fiscal_date",
        "calendar",
        "many-to-one",
    ):
        return stop("Physical contract mismatch.")
    formula = model["metrics"][ctx["formula"]]
    # Fixture clock is fixed. Only complete Sunday–Saturday windows are eligible.
    days = db.execute("""SELECT fiscal_week, min(fiscal_date), max(fiscal_date), count(*),
        count(distinct fiscal_date) FROM calendar GROUP BY 1
        HAVING max(fiscal_date) < DATE '2026-12-12' ORDER BY 1 DESC LIMIT 2""").fetchall()
    if len(days) != 2:
        return stop("Missing fiscal period.", "Qualified")
    current, prior = days
    steps.append(
        dict(
            expression=formula,
            unit="lines" if ctx["metric"] == "Lines" else "USD",
            periods=[list(map(str, d[:3])) for d in days],
            contract=model,
        )
    )
    where = model["filter"] + " AND fiscal_week IN (?, ?)" + "".join(f" AND {k} = ?" for k in filters)
    args = [current[0], prior[0], *filters.values()]
    sql = f"""SELECT fiscal_week, {dim}, {formula} AS value
FROM {source} JOIN {cal} USING ({key})
WHERE {where}
GROUP BY 1, 2 ORDER BY 1 DESC, 3 DESC, 2"""
    rows = db.execute(sql, args).fetchall()
    # Control totals bypass the join and use date ranges directly.
    control = f"""SELECT {formula}, count(distinct fiscal_date)
FROM {source} WHERE {model["filter"]} AND fiscal_date BETWEEN ? AND ?""" + "".join(
        f" AND {k} = ?" for k in filters
    )
    controls = [db.execute(control, [d[1], d[2], *filters.values()]).fetchall()[0] for d in days]
    steps.append(
        dict(
            sql=sql,
            parameters=args,
            rows=rows,
            control_sql=control,
            control_parameters=[[str(d[1]), str(d[2]), *filters.values()] for d in days],
            controls=controls,
        )
    )
    watermark = "2026-12-04" if stale else "2026-12-05"
    checks = {
        "SHACL": conforms,
        "Certified metric": True,
        "Unique line grain": db.execute("SELECT count(*)=count(distinct line_id) FROM fact_sales").fetchall()[
            0
        ][0],
        "Comparable weeks": all(d[3:] == (7, 7) and (d[2] - d[1]).days == 6 for d in days)
        and (current[1] - prior[2]).days == 1
        and str(current[2]) == "2026-12-05",
        "Complete daily coverage": all(n == 7 for _, n in controls),
        "Freshness": watermark >= str(current[2]),
        "Reconciliation": all(
            total == sum(x for w, _, x in rows if w == d[0]) for d, (total, _) in zip(days, controls)
        ),
    }
    run = L["run-" + uuid4().hex[:10]]
    provenance = Graph()
    provenance.bind("lab", L)
    provenance.add((run, RDF.type, PROV.Activity))
    for used in (L[source], L[ctx["metric"]], L[cal]):
        provenance.add((run, PROV.used, used))
    provenance.add((URIRef(str(run) + "/result"), PROV.wasGeneratedBy, run))
    steps.append(
        dict(
            checks=checks,
            data_as_of=watermark,
            query_id=str(run),
            metric=ctx["metric"],
            version=ctx["version"],
            source=source,
            provenance=provenance.serialize(),
            limitation="Arithmetic changes cannot prove causality.",
        )
    )
    if not all(checks.values()):
        return stop(
            "Answer withheld. Failed checks — " + ", ".join(k for k, v in checks.items() if not v),
            "Qualified",
        )
    groups: dict[str, list[int]] = {}
    for week, name, amount in rows:
        groups.setdefault(name, [0, 0])[int(week == prior[0])] = amount
    label = labels[ctx["metric"]]
    if channel:
        label = channel.title() + " " + label.lower()
    if region:
        label += " in " + region.title()
    steps.append(
        dict(
            label=label,
            now=controls[0][0],
            prior=controls[1][0],
            groups=groups,
            dimension=dim,
            money=ctx["metric"] != "Lines",
        )
    )
    out["state"] = "Verified"
    return out
