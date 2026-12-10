"""Compose the incident outbox and environment-selected delivery adapters."""

from pathlib import Path

from . import outbox
from .adapters import configured_routes, senders


def publish(data: Path, key: str, payload: dict) -> None:
    """Record the first occurrence and its selected destinations atomically."""
    outbox.enqueue(data, key, payload, configured_routes())


def dispatch(data: Path) -> dict:
    """Attempt due deliveries and report outcomes observed by this dispatcher."""
    return outbox.deliver(data, senders(data))
