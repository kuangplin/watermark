"""Errors raised by product quality checks."""

from __future__ import annotations


class QualityError(ValueError):
    """Carry a failed data-quality rule and its observed measurements."""

    def __init__(self, message: str, rule: str = "data_quality", **facts: object) -> None:
        """Bind the rule identifier and contextual facts to the failure."""
        super().__init__(message)
        self.diagnostic = {"rule": rule, **facts}
