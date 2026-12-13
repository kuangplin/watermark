"""Compile a controlled retail model into SQL and virtual RDF bindings."""

import yaml, rdflib
from duckdb import DuckDBPyConnection
from contracts import Release, model_schema
from pyshacl import validate
from pathlib import Path

ROOT = Path(__file__).resolve().parent
M = model_schema.validate_python(yaml.safe_load((ROOT / "model.yaml").read_text()))
entities = M["entities"]
metrics = M["metrics"]
dims = M["dimensions"]
base = "https://retail.example/"
prefix = f"@prefix : <{base}> .\n"


def token(label: str) -> str:
    return label.title().replace(" ", "")


def expression(name: str, path: tuple[str, ...] = ()) -> str:
    """Expand dependencies recursively. A cycle is a contract error."""
    if name in path or name not in metrics:
        raise ValueError("Invalid dependency " + " -> ".join((*path, name)))
    op, args, _ = metrics[name]
    if op == "sum":
        return f"SUM({args})"
    if op == "distinct":
        return f"COUNT(DISTINCT {args})"
    parts = [expression(x, (*path, name)) for x in args.split(",")]
    if op == "subtract":
        return "(" + " - ".join(parts) + ")"
    if op == "ratio" and len(parts) == 2:
        return f"({parts[0]} / NULLIF({parts[1]}, 0))"
    raise ValueError(op)


def compile_graph(db: DuckDBPyConnection, releases: dict[str, Release]) -> tuple[str, str, str]:
    """One schema walk keeps RDF links and relational joins in sync."""
    # Only the reviewed fixture uses the first-column-as-key convention.
    cols = {t: [r[0] for r in db.execute("describe refined_" + t).fetchall()] for t in entities}
    targets = {fields[0]: t for t, fields in cols.items()}
    if len(targets) != len(cols):
        raise ValueError("Ambiguous key")
    mapping = prefix + "@prefix rr: <http://www.w3.org/ns/r2rml#> .\n"
    ontology = (
        prefix
        + """@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix prov: <http://www.w3.org/ns/prov#> .
:Metric a owl:Class .
:Dimension a owl:Class .
"""
    )
    joins = []
    for table, cls in entities.items():
        fields = cols[table]
        key = fields[0]
        duplicates = (
            f"SELECT {key} FROM refined_{table} GROUP BY 1 HAVING count(*)>1 OR {key} IS NULL"
        )
        if db.execute(duplicates).fetchone():
            raise ValueError("Nonunique " + table)
        ontology += f':{cls} a owl:Class ; prov:wasDerivedFrom :refined_{table} .\n:refined_{table} :run "{releases[table]["run"]}" .\n'
        mapping += f':Map{cls} rr:logicalTable [rr:tableName "refined_{table}"]; rr:subjectMap [rr:template "{base}{cls}/{{{key}}}"; rr:class :{cls}]'
        for k in fields:
            mapping += (
                f';\n rr:predicateObjectMap [rr:predicate :{k}; rr:objectMap [rr:column "{k}"]]'
            )
            ontology += f':{k} a owl:DatatypeProperty ; :column "refined_{table}.{k}" .\n'
            if k != key and k in targets:
                dest = targets[k]
                target = entities[dest]
                if db.execute(
                    f"select 1 from refined_{table} a left join refined_{dest} b using ({k}) where b.{k} is null limit 1"
                ).fetchone():
                    raise ValueError("Missing " + dest)
                ontology += f':has{target} a owl:ObjectProperty ; rdfs:domain :{cls} ; rdfs:range :{target} ; :cardinality "many-to-one" .\n'
                mapping += f';\n rr:predicateObjectMap [rr:predicate :has{target}; rr:objectMap [rr:template "{base}{target}/{{{k}}}"]]'
                # A line can have several refunds. Join only after aggregating them.
                if table != "refunds":
                    joins.append(f"JOIN refined_{dest} USING ({k})")
        mapping += " .\n\n"
    for d, field in dims.items():
        ontology += f":By{d} a :Dimension ; :field :{field.split('.')[1]} ; :entity :{entities[field.split('.')[0]]} .\n"
    ontology += (
        ":refunded :uses :amount ; :field :amount ; :entity :Refund ; :groupKey :line_id .\n"
    )
    for name, (op, args, unit) in metrics.items():
        inputs = ", ".join(":" + (token(a) if a in metrics else a) for a in args.split(","))
        ontology += (
            f':{token(name)} a :Metric ; rdfs:label "{name}" ; :owner "{M["owner"]}" ; :grain :SaleLine ; :operation "{op}" ; :unit "{unit}" ; :uses {inputs} ; :formula "{expression(name)}" ; :dimension '
            + ", ".join(":By" + d for d in dims)
            + " .\n"
        )
    validate_graph(mapping, ontology)
    return mapping, ontology, "\n".join(joins)


def validate_graph(mapping: str, ontology: str) -> None:
    """SHACL checks required metadata. SPARQL follows calculated fields to storage."""
    rdflib.Graph().parse(data=mapping, format="turtle")

    graph = rdflib.Graph().parse(data=ontology, format="turtle")
    valid, _, report = validate(graph, shacl_graph=str(ROOT / "shapes.ttl"))
    if not valid:
        raise ValueError(report)
    lineage = list(
        graph.query(
            "PREFIX : <https://retail.example/> SELECT DISTINCT ?m WHERE { ?m a :Metric ; :uses+/:column ?physical }"
        )
    )
    if len(lineage) != len(metrics):
        raise ValueError("Unmapped metric")


def sql(dim: str, joins: str) -> str:
    """The cohort follows sale dates, while the cutoff follows refund dates."""
    field = dims[dim].split(".")[1] if dim else "'Total'"
    if dim == "Week":
        field = "strftime(date_trunc('week',sold::date),'%Y-%m-%d')"
    measures = ",\n  ".join(f'{expression(n)} AS "{n}"' for n in metrics)
    return f"""WITH credits AS (
  SELECT line_id, SUM(amount) AS credit
  FROM refined_refunds WHERE posted::date <= DATE '{M["as_of"]}'
  GROUP BY line_id
), cohort AS (
  SELECT *, COALESCE(credit,0) AS refunded
  FROM refined_purchases
  {joins}
  LEFT JOIN credits USING (line_id)
  WHERE sold::date BETWEEN DATE '{M["week_start"]}' AND DATE '{M["as_of"]}'
)
SELECT {field} AS segment,
  {measures}
FROM cohort GROUP BY 1 ORDER BY 1"""


sparql = (ROOT / "query.rq").read_text()
