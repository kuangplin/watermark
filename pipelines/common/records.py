"""Validation shared by the reviewed, local source readers."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Collection, Mapping, Sequence
from datetime import date
from typing import Union


Cell = Union[str, int, bool, date, None]


class InputError(ValueError):
    """Identify the rejected field or row and its failed input rule."""

    def __init__(
        self, message: str, rule: str, row: int | None = None, field: str | None = None, **facts: object
    ) -> None:
        """Attach rule, location and measured facts to the input error."""
        super().__init__(message)
        self.diagnostic = {"rule": rule, "source_row": row, "field": field, **facts}


def check_header(header: Sequence[str], columns: Mapping[str, str]) -> None:
    """Require every declared column exactly once in the source header."""
    if len(header) != len(columns) or set(header) != set(columns):
        raise InputError(
            "Source columns differ from the approved columns",
            "input_columns",
            expected=list(columns),
            actual="Headers differ from approved columns",
            check_name="schema_columns",
        )


def typed_value(value: object, kind: str) -> Cell:
    """Convert an input cell according to its declared data type."""
    if kind == "VARCHAR" and isinstance(value, str):
        return value
    if kind == "BIGINT":
        if type(value) is int or (isinstance(value, str) and re.fullmatch(r"[+-]?[0-9]+", value)):
            number = int(value)
            if -(2**63) <= number < 2**63:
                return number
    if kind == "BOOLEAN":
        if type(value) is bool:
            return value
        if type(value) is int and value in (0, 1):
            return bool(value)
        if isinstance(value, str) and value.lower() in ("true", "false", "0", "1"):
            return value.lower() in ("true", "1")
    if kind == "DATE" and isinstance(value, str):
        day = date.fromisoformat(value)
        if day.isoformat() == value:
            return day
    raise ValueError("invalid value")


def typed_row(
    record: object, columns: Mapping[str, str], number: int, optional: Collection[str] = ()
) -> tuple[Cell, ...]:
    """Validate record fields and emit values in contract order."""
    if not isinstance(record, dict) or record.keys() != columns.keys():
        raise InputError(
            f"Unexpected fields at source row {number}", "input_shape", number, check_name="schema_columns"
        )
    result: list[Cell] = []
    for name, kind in columns.items():
        if record[name] is None:
            if name not in optional:
                raise InputError(
                    f"Required {name} is null at source row {number}",
                    "input_type",
                    number,
                    name,
                    expected=kind,
                    actual="NULL",
                    check_name=f"schema_required_{name}",
                )
            result.append(None)
            continue
        try:
            result.append(typed_value(record[name], kind))
        except (ValueError, OverflowError) as exc:
            raise InputError(
                f"Invalid {name} at source row {number} (expected {kind})",
                "input_type",
                number,
                name,
                expected=kind,
                actual=f"Invalid {type(record[name]).__name__} value",
                check_name=f"schema_type_{name}",
            ) from exc
    return tuple(result)


def report_digest(rows):
    """Hash typed rows in any order, retaining duplicate counts and column order."""
    encoded = sorted(json.dumps(row, default=str, separators=(",", ":")) for row in rows)
    return hashlib.sha256("\n".join(encoded).encode()).hexdigest()
