"""Reviewed file formats shared by contract validation, ingestion, fixtures and previews."""

from types import MappingProxyType

# A delimited format uses UTF-8, a header, CSV quoting and a suffix matching its kind.
DELIMITERS = MappingProxyType(
    {
        "csv": ",",
        "tsv": "\t",
    }
)
SOURCE_KINDS = (*DELIMITERS, "sqlite", "pubsub", "pipeline")
WATCH_SUFFIXES = MappingProxyType({**{kind: "." + kind for kind in DELIMITERS}, "pubsub": ".jsonl"})
