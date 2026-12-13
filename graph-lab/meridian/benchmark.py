"""Exercise hand-calculated business questions through the actual constrained planner."""

from __future__ import annotations

import math
from typing import Any

import yaml

from . import HERE
from .build import Record
from .runtime import Store
from .tools import Request, execute


def same(actual: Any, expected: Any) -> bool:
    """Check group labels and multiplicities exactly. Tolerate floating-point roundoff only."""
    if isinstance(expected, list):
        return (
            isinstance(actual, list)
            and len(actual) == len(expected)
            and all(same(a, b) for a, b in zip(actual, expected))
        )
    if isinstance(expected, float):
        return isinstance(actual, (float, int)) and math.isclose(
            actual, expected, rel_tol=1e-10, abs_tol=1e-12
        )
    return bool(actual == expected)


def evaluate(store: Store) -> Record:
    """Every accepted number needs an evidence ID and a matching control report."""
    examples = yaml.safe_load((HERE / "golden.yaml").read_text())
    tests = {
        **{q: [[v]] for q, v in examples["totals"].items()},
        **examples["queries"],
        **examples["refusals"],
    }
    failed = []
    metrics = set()
    for question, expected in tests.items():
        answer = execute(store, Request(action="ask", question=question))
        if isinstance(expected, str):
            good = expected == answer["status"] and "answer" not in answer
        else:
            good = (
                answer["status"] == "Verified"
                and same(answer["answer"]["rows"], expected)
                and answer["evidence"]["id"]
            )
            if question in examples["totals"] and good:
                key = answer["intent"]["metric"]
                metrics.add(key)
                good = key == question.replace(" ", "_")
        if not good:
            failed.append(
                dict(
                    question=question,
                    expected=expected,
                    actual=answer.get("answer", {}).get("rows", answer["message"]),
                )
            )
    if metrics != set(store.catalog["metrics"]):
        failed.append(dict(missing=sorted(set(store.catalog["metrics"]) - metrics)))
    return dict(
        questions=len(tests), metrics=len(metrics), refusals=len(examples["refusals"]), failed=failed
    )
