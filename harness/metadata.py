"""Read declarative pipeline metadata without constructing Python objects or expanding aliases."""

from __future__ import annotations

import json
import typing
from collections.abc import Hashable
from pathlib import Path

import yaml


class MetadataLoader(yaml.SafeLoader):
    """Read declarative YAML while rejecting ambiguous or indirect values."""

    def compose_node(self, parent: yaml.Node | None, index: int | yaml.Node | None) -> yaml.Node | None:
        """Reject YAML aliases before constructing metadata nodes."""
        if self.check_event(yaml.AliasEvent):
            raise ValueError("YAML aliases are unsupported in pipeline metadata")
        # PyYAML also passes None and mapping-key nodes; the pinned stub only lists int.
        return super().compose_node(parent, typing.cast(int, index))

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Hashable, typing.Any]:
        """Reject repeated keys while constructing a metadata mapping."""
        keys = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=deep)
            if not isinstance(key, str):
                raise ValueError("Pipeline metadata keys must be strings")
            if key in keys:
                raise ValueError(f"Duplicate YAML key: {key}")
            keys.add(key)
        return super().construct_mapping(node, deep)


def parse_yaml(text: str | bytes) -> typing.Any:
    """Load one document; contract validation checks all domain types afterward."""
    try:
        return yaml.load(text, Loader=MetadataLoader)
    except yaml.YAMLError as exc:
        raise ValueError(f"Invalid YAML: {exc}") from exc


def yaml_text(value: object) -> str:
    """Serialize metadata in its declared field order."""
    return yaml.safe_dump(value, sort_keys=False, allow_unicode=True, width=100)


def resolve_file(stem: str | Path) -> Path:
    """Keep existing JSON workspaces readable; new workspace files default to YAML."""
    stem = Path(stem)
    paths = [stem.with_suffix(s) for s in (".yaml", ".yml", ".json")]
    existing = [p for p in paths if p.exists() or p.is_symlink()]
    if len(existing) > 1:
        raise ValueError(f"Multiple metadata files for {stem}; keep a single definition")
    return existing[0] if existing else paths[0]


def equivalent(left: object, right: object) -> bool:
    """Compare manifest semantics with type-sensitive equality."""
    try:
        return json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True)
    except (TypeError, ValueError):
        return False
