"""Errors raised by product quality checks."""


class QualityError(ValueError):
    """Carry a failed data-quality rule and its observed measurements."""

    def __init__(self, message, rule="data_quality", **facts):
        """Bind the rule identifier and contextual facts to the failure."""
        super().__init__(message)
        self.diagnostic = {"rule": rule, **facts}
