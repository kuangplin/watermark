"""Keep the project graph, accepted definitions and publication events in one atomic record."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from owlrl import DeductiveClosure, OWLRL_Semantics  # type: ignore[import-untyped]
from rdflib import Graph, Literal, Namespace, RDF, RDFS, OWL, URIRef

from pipelines.common.product_layout import workspace_file

WM = Namespace("https://watermark.example/")


def graph_for(products: dict) -> dict:
    """Resolve transitive upstream dependencies and shared business dimensions."""
    graph = Graph()
    graph.bind("wm", WM)
    graph.add((WM.dependsOn, RDF.type, OWL.TransitiveProperty))
    graph.add((WM.dependsOn, OWL.inverseOf, WM.impacts))
    graph.add((WM.Metric, RDFS.subClassOf, WM.AnalyticalConcept))
    for name, binding in products.items():
        spec = binding["spec"]
        source = spec["source"]
        graph.parse(data=binding["artifacts"]["metadata.ttl"], format="turtle")
        metric = WM[name + "/" + spec["metric"]]
        product = WM["semantic/" + name]
        graph.add((product, RDF.type, WM.SemanticProduct))
        graph.add((metric, WM.dependsOn, product))
        chain = [product, WM["product/" + source]] + [
            WM[stage + "/" + source] for stage in ("refined", "trusted", "raw")
        ]
        for child, parent in zip(chain, chain[1:]):
            graph.add((child, WM.dependsOn, parent))
        graph.add((chain[1], WM.run, Literal(binding["run"])))
        graph.add((chain[1], WM.release, Literal(binding["release_id"])))
        graph.add((chain[1], WM.owner, Literal(binding["physical_owner"])))
        for dim in spec["dimensions"]:
            concept = WM["dimension/" + spec.get("concepts", {}).get(dim, name + "/" + dim)]
            graph.add((concept, RDF.type, WM.Dimension))
            graph.add((metric, WM.groupsBy, concept))
    original = set(graph)
    DeductiveClosure(OWLRL_Semantics).expand(graph)

    def short(node: object) -> str:
        """Keep vocabulary prefixes visible and literal values intact."""
        return node.n3(graph.namespace_manager) if isinstance(node, URIRef) else str(node)

    triples = sorted(
        [
            [short(s), short(p), short(o), "recorded" if (s, p, o) in original else "inferred"]
            for s, p, o in graph
            if str(s).startswith(str(WM))
            and ((s, p, o) in original or p in (WM.dependsOn, WM.impacts) or o == WM.AnalyticalConcept)
        ]
    )
    shared = graph.query("""PREFIX wm: <https://watermark.example/>
    SELECT ?left ?concept ?right WHERE {
      ?left wm:groupsBy ?concept . ?right wm:groupsBy ?concept .
      FILTER (str(?left) < str(?right))
    } ORDER BY ?left ?concept ?right""")
    return dict(triples=triples, shared=[[short(i) for i in row] for row in shared if isinstance(row, tuple)])


def checksum(record: dict) -> str:
    """Detect accidental changes to either graph metadata or bindings."""
    return hashlib.sha256(json.dumps(record, sort_keys=True).encode()).hexdigest()


def load(root: Path) -> dict:
    """Read the registry while the caller holds the project lock."""
    path = workspace_file(root, ".watermark/semantic/registry.json")
    if not path.exists():
        return dict(products={}, events=[], revision=None, triples=[], shared=[])
    state = json.loads(path.read_text())
    if not isinstance(state, dict) or state.pop("checksum", None) != checksum(state):
        raise ValueError("Semantic registry integrity failure")
    return state


def publish(root: Path, state: dict, changes: dict, reason: str) -> dict:
    """Activate the entire batch and its graph together or leave the pointer unchanged."""
    products = {**state["products"], **changes}
    graph = graph_for(products)
    event = dict(reason=reason, at=datetime.now(timezone.utc).isoformat(), changes=changes, parent=state["revision"])
    event["revision"] = checksum(event)
    updated = dict(products=products, events=state["events"] + [event], revision=event["revision"], **graph)
    path = workspace_file(root, ".watermark/semantic/registry.json")
    path.parent.mkdir(exist_ok=True, parents=True)
    temp = path.with_name(uuid4().hex)
    with temp.open("x") as out:
        json.dump(dict(updated, checksum=checksum(updated)), out)
    temp.replace(path)
    return updated


def history(state: dict, name: str) -> list[dict]:
    """Show revisions affecting one product without repeating all its test data."""
    return [
        dict(
            revision=e["revision"],
            at=e["at"],
            reason=e["reason"],
            run=e["changes"][name]["run"],
            release=e["changes"][name]["release_id"],
            checks=e["changes"][name]["checks"],
        )
        for e in reversed(state["events"])
        if name in e["changes"]
    ]
