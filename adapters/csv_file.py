"""Read one complete CSV file. Retention uses the original bytes."""
import csv
from io import BytesIO, TextIOWrapper

from adapters.records import InputError, check_header, typed_row


def rows(payload, columns):
    with TextIOWrapper(BytesIO(payload), encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        try:
            header = next(reader, [])
            check_header(header, columns)
            for record in reader:
                if len(record) != len(header):
                    raise InputError(f"Unexpected field count at source row {reader.line_num}",
                                     "input_shape", reader.line_num, expected=len(header), actual=len(record),
                                     measure="Fields")
                yield typed_row(dict(zip(header, record)), columns, reader.line_num)
        except (UnicodeDecodeError, csv.Error) as exc:
            raise InputError("Invalid UTF-8 CSV", "csv_format", reader.line_num) from exc
