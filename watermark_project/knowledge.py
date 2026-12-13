"""Translate checked product keys, joins and metric dependencies to W3C artifacts."""

from __future__ import annotations

from owlrl import DeductiveClosure, OWLRL_Semantics  # type: ignore[import-untyped]
from pyshacl import validate
from rdflib import Graph, Literal, Namespace, OWL, PROV, RDF, RDFS, URIRef

BASE = "https://watermark.example/"
WM = Namespace(BASE)
SHAPES = """@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix wm: <https://watermark.example/> .
wm:MetricShape a sh:NodeShape ; sh:targetClass wm:Metric ;
    sh:property [ sh:path wm:owner ; sh:minCount 1 ; sh:maxCount 1 ] ;
    sh:property [ sh:path wm:expression ; sh:minCount 1 ; sh:maxCount 1 ] ;
    sh:property [ sh:path wm:usesModel ; sh:class wm:Model ; sh:minCount 1 ; sh:maxCount 1 ] ;
    sh:property [ sh:path wm:dependsOn ; sh:minCount 1 ] .
wm:ProductShape a sh:NodeShape ; sh:targetClass wm:Product ;
    sh:property [ sh:path wm:key ; sh:minCount 1 ; sh:maxCount 1 ] ;
    sh:property [ sh:path wm:owner ; sh:minCount 1 ; sh:maxCount 1 ] ;
    sh:property [ sh:path wm:release ; sh:minCount 1 ; sh:maxCount 1 ] .
"""


def r2rml(base: str, products: dict) -> str:
    """Map a refined column once as a value, plus a resource link for each foreign key."""
    blocks = [f"@prefix rr: <http://www.w3.org/ns/r2rml#> .\n@prefix ex: <{base}> ."]
    for name, product in products.items():
        entity, key = product["entity"], product["key"]
        declarations = [
            f"ex:map_{name} a rr:TriplesMap",
            f'rr:logicalTable [ rr:tableName "refined_{name}" ]',
            f'rr:subjectMap [ rr:template "{base}{entity}/{{{key}}}" ; rr:class ex:{entity} ]',
        ]
        for field in product["columns"]:
            declarations.append(
                f'rr:predicateObjectMap [ rr:predicate ex:{name}_{field} ; rr:objectMap [ rr:column "{field}" ] ]'
            )
        for field, target in product.get("links", {}).items():
            parent = products[target]["entity"]
            declarations.append(
                f'rr:predicateObjectMap [ rr:predicate ex:{name}_to_{field} ; rr:objectMap [ rr:template "{base}{parent}/{{{field}}}" ] ]'
            )
        blocks.append(" ;\n    ".join(declarations) + " .")
    ttl = "\n\n".join(blocks) + "\n"
    Graph().parse(data=ttl, format="turtle")
    return ttl


def artifacts(catalog: dict) -> dict[str, str]:
    """Keep facts in DuckDB. Infer only dependencies and validate the metadata itself."""
    g = Graph()
    base = BASE + catalog["name"] + "/"
    ns = Namespace(base)
    g.bind("wm", WM)
    g.bind("ex", ns)
    g.bind("prov", PROV)
    inference = Graph()
    inference.add((WM.dependsOn, RDF.type, OWL.TransitiveProperty))

    def edge(child: URIRef, parent: URIRef) -> None:
        """Keep immediate lineage distinct from transitive upstream dependencies."""
        g.add((child, PROV.wasDerivedFrom, parent))
        inference.add((child, WM.dependsOn, parent))

    for name, p in catalog["products"].items():
        node = ns["product/" + name]
        entity = ns[p["entity"]]
        g.add((node, RDF.type, WM.Product))
        g.add((node, WM.key, Literal(p["key"])))
        g.add((node, WM.owner, Literal(p["owner"])))
        g.add((node, WM.release, Literal(p["release"])))
        g.add((node, PROV.wasGeneratedBy, ns["run/" + p["run"]]))
        g.add((node, WM.describes, entity))
        g.add((entity, RDF.type, OWL.Class))
        g.add((entity, RDFS.subClassOf, WM.Record))
        for field, kind in p["columns"].items():
            column = ns[name + "_" + field]
            g.add((column, RDF.type, OWL.DatatypeProperty))
            g.add((column, RDFS.domain, entity))
            g.add((column, WM.column, Literal("refined_" + name + "." + field)))
            g.add((column, WM.datatype, Literal(kind)))
        for field, target in p.get("links", {}).items():
            link = ns[name + "_to_" + field]
            g.add((link, RDF.type, OWL.ObjectProperty))
            g.add((link, RDFS.domain, entity))
            g.add((link, RDFS.range, ns[catalog["products"][target]["entity"]]))
            g.add((link, OWL.inverseOf, ns[name + "_from_" + field]))
            g.add((link, WM.column, Literal("refined_" + name + "." + field)))
            g.add((link, WM.cardinality, Literal("many-to-one")))
    for name, model in catalog["models"].items():
        node = ns["model/" + name]
        g.add((node, RDF.type, WM.Model))
        g.add((node, WM.grain, Literal(model["key"])))
        for source in model["sources"]:
            group = "product" if source in catalog["products"] else "model"
            edge(node, ns[group + "/" + source])
    for name, metric in catalog["metrics"].items():
        node = ns["metric/" + name]
        model = ns["model/" + metric["model"]]
        edge(node, model)
        g.add((node, RDF.type, WM.Metric))
        g.add((node, RDFS.label, Literal(name.replace("_", " "))))
        g.add((node, RDFS.comment, Literal(metric["description"])))
        g.add((node, WM.usesModel, model))
        g.add((node, WM.version, Literal(catalog["version"])))
        for alias in metric.get("aliases", []):
            g.add((node, WM.alias, Literal(alias)))
        for key in ("owner", "expression", "unit"):
            g.add((node, WM[key], Literal(metric[key])))
        for dimension in catalog["models"][metric["model"]]["dimensions"]:
            g.add((node, WM.dimension, ns["dimension/" + dimension]))
        for parent in metric["inputs"]:
            edge(node, ns["metric/" + parent])
    g.add((WM.dependsOn, RDF.type, OWL.TransitiveProperty))
    DeductiveClosure(OWLRL_Semantics).expand(inference)
    for triple in inference.triples((None, WM.dependsOn, None)):
        g.add(triple)
    ok, _, report = validate(g, shacl_graph=Graph().parse(data=SHAPES, format="turtle"))
    if not ok:
        raise ValueError(str(report))
    return {"metadata.ttl": g.serialize(), "mapping.ttl": r2rml(base, catalog["products"]), "shapes.ttl": SHAPES}
