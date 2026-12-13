"""One allowlisted tool boundary for the HTTP application, terminal, benchmark and MCP."""

from __future__ import annotations

import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from rdflib import URIRef

from . import MODEL
from .agent import EXAMPLES, ask, paths
from .build import Record
from .course import lessons
from .desk import Role, desk, packet
from .faults import LAYERS, cases, experiment
from .graph import EX, compare, impact, lineage, parse
from .reports import legacy, pipeline, reconcile, trace
from .runtime import Store, measure

Action = Literal[
    "overview",
    "legacy",
    "trace",
    "product",
    "metric",
    "lineage",
    "impact",
    "graph",
    "ask",
    "compare",
    "incident",
    "desk",
    "checks",
    "guide",
    "history",
]


class Request(BaseModel):
    """Accept small named arguments. No SQL strings, arbitrary paths or executables."""

    model_config = ConfigDict(extra="forbid", strict=True, str_max_length=300)
    action: Action
    learner: str = Field(default="local", pattern="^[A-Za-z0-9_-]{1,64}$")
    period: Literal["both", "W1", "W2"] = "both"
    name: str = ""
    group: str = ""
    filters: dict[str, str] = Field(default_factory=dict, max_length=4)
    question: str = ""
    role: Role = "analyst"
    command: str = ""
    expected: int = Field(default=-1, ge=-1)
    team: str = ""
    prediction: str = ""
    proof: str = ""
    refresh: bool = False


def describe(store: Store, metric: str) -> Record:
    """Join the metric contract, inferred sources and the RDF descriptions of its direct inputs."""
    graph = lineage(store, metric)
    metadata = (store.folder / "metadata.ttl").read_text()
    rdf = parse(metadata)
    subject = URIRef(EX + "metric/" + metric)
    triples = sorted(
        [[str(p).split("/")[-1], str(obj).replace(EX, "")] for p, obj in rdf.predicate_objects(subject)]
    )
    maps = (store.folder / "mapping.ttl").read_text().split("\n\n")
    mapping = {block.split(" ", 1)[0][7:]: block for block in maps if block.startswith("ex:map_")}
    return dict(
        **graph,
        triplesForMetric=triples,
        mappings=mapping,
        shapes=(store.folder / "shapes.ttl").read_text(),
        metric=store.catalog["metrics"][metric],
    )


def commands(store: Store) -> list[Record]:
    """Show the local CLI transcript when it exists. Never invent commands for sample mode."""
    path = store.root / "commands.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()[-200:]] if path.exists() else []


def execute(store: Store, q: Request) -> Record:
    """Dispatch exactly one typed operation, with a separate check for every state change."""
    action = q.action
    if action == "overview":
        return dict(
            mode=store.mode,
            live=store.live,
            revision=store.revision,
            catalog=store.catalog,
            profile=store.profile,
            examples=EXAMPLES,
            incidents=cases(),
            layers=LAYERS,
        )
    if action == "legacy":
        return legacy(store, q.period)
    if action == "trace":
        return trace(store, q.name)
    if action == "product":
        return pipeline(store, q.name)
    if action == "metric":
        groups = tuple(q.group.split(",")) if q.group else ()
        with store.db() as db:
            info = measure(db, store.catalog, q.name, groups, q.filters, plan=True)
            model = store.catalog["metrics"][q.name]["model"]
            return dict(
                **info,
                modelSql=(MODEL / f"{model}.sql").read_text(),
                metric=store.catalog["metrics"][q.name],
                sources=lineage(store, q.name)["rows"],
                revision=store.revision,
            )
    if action == "lineage":
        return describe(store, q.name)
    if action == "impact":
        return impact(store, q.name)
    if action == "graph":
        return compare(store, q.refresh)
    if action == "ask":
        return ask(store, q.question)
    if action == "compare":
        return paths(store)
    if action == "incident":
        if q.command not in ("run", "repair"):
            raise ValueError("Choose run or repair")
        return experiment(store, q.name, q.prediction, q.command == "repair", q.proof)
    if action == "desk":
        report = desk(store, q.learner, q.role, q.command, q.team, q.expected)
        return dict(**report, markdown=packet(report, store.revision))
    if action == "history":
        return dict(commands=commands(store))
    if action == "guide":
        return dict(lessons=[lesson.model_dump(by_alias=True) for lesson in lessons()])
    return reconcile(store)
