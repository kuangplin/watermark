"""Read locally captured, newline-delimited Pub/Sub envelopes."""

import json

from pipelines.common.records import InputError, typed_row


def unique_keys(pairs):
    """Reject duplicate fields in a message envelope or payload."""
    mapping = dict(pairs)
    if len(mapping) != len(pairs):
        raise ValueError("Repeated JSON property")
    return mapping


def rows(payload, columns, optional=()):
    """Decode message lines into typed records for the raw layer."""
    for number, line in enumerate(payload.splitlines(), 1):
        try:
            envelope = json.loads(line.decode("utf-8"), object_pairs_hook=unique_keys)
        except (UnicodeDecodeError, ValueError) as exc:
            raise InputError(f"Invalid Pub/Sub JSON at line {number}", "pubsub_json", number) from exc
        if (
            not isinstance(envelope, dict)
            or envelope.keys() != {"message_id", "data"}
            or not isinstance(envelope["message_id"], str)
            or not envelope["message_id"].strip()
        ):
            raise InputError(f"Invalid Pub/Sub envelope at line {number}", "pubsub_envelope", number)
        yield typed_row(envelope["data"], columns, number, optional)
