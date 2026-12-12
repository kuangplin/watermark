"""Read a complete delimited file with CSV quoting. Retention uses the original bytes."""

from __future__ import annotations

import csv
from collections.abc import Collection, Iterator, Mapping
from io import BytesIO, TextIOWrapper

from pipelines.common.records import Cell, InputError, check_header, typed_row


def rows(
    payload: bytes,
    columns: Mapping[str, str],
    optional: Collection[str] = (),
    *,
    delimiter: str = ",",
    kind: str = "csv",
) -> Iterator[tuple[Cell, ...]]:
    """Decode delimited records into typed rows in the contract's column order."""
    with TextIOWrapper(BytesIO(payload), encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, delimiter=delimiter, strict=True)
        try:
            header = next(reader, [])
            check_header(header, columns)
            for record in reader:
                if len(record) != len(header):
                    raise InputError(
                        f"Unexpected field count at source row {reader.line_num}",
                        "input_shape",
                        reader.line_num,
                        expected=len(header),
                        actual=len(record),
                        measure="Fields",
                    )
                values: dict[str, str | None] = dict(zip(header, record))
                for name in optional:
                    if values[name] == "":
                        values[name] = None
                yield typed_row(values, columns, reader.line_num, optional)
        except (UnicodeDecodeError, csv.Error) as exc:
            raise InputError(f"Invalid UTF-8 {kind.upper()}", f"{kind}_format", reader.line_num) from exc
