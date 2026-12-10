"""Define the delivery boundary used by the incident dispatcher."""

from typing import Protocol


class AlertPort(Protocol):
    """Accept one incident and raise on a retryable delivery failure."""

    def __call__(self, key: str, payload: dict) -> None:
        """Deliver the identified event or raise if delivery is uncertain."""
        ...
