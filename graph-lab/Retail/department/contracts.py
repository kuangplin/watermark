"""Shared wire types. Preserve the public JSON format used by saved traces."""

from typing import Literal, Optional, Union
from typing_extensions import TypedDict
from pydantic import TypeAdapter

Metric = tuple[
    Literal["sum", "distinct", "subtract", "ratio"],
    str,
    Literal["USD", "units", "orders", "people", "fraction"],
]


class Model(TypedDict):
    owner: str
    week_start: str
    as_of: str
    entities: dict[str, str]
    dimensions: dict[str, str]
    metrics: dict[str, Metric]


class Release(TypedDict):
    run: str
    release: str
    rows: int


class Report(TypedDict):
    sql: str
    # DuckDB returns a segment label followed by the measures in YAML order.
    rows: list[list[Optional[Union[int, float, str]]]]


class Virtual(TypedDict):
    sparql: str
    queryId: str
    native: str
    bindings: list[dict[str, str]]


class Trace(Virtual):
    lines: int
    releases: dict[str, Release]
    ontology: str
    mapping: str
    model: Model
    results: dict[str, Report]


model_schema = TypeAdapter(Model)
trace_schema = TypeAdapter(Trace)
