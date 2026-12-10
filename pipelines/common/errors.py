"""Errors raised by product quality checks."""


class QualityError(ValueError):
    def __init__(self, message, rule="data_quality", **facts):
        super().__init__(message)
        self.diagnostic = {"rule": rule, **facts}
