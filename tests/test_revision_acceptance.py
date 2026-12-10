"""Check the independent verifier's expected rows for corrected deliveries."""

from __future__ import annotations

import typing
import unittest
from pathlib import Path
from unittest.mock import patch

from harness import acceptance


class RevisionAcceptanceTests(unittest.TestCase):
    """Compare candidate outputs with the verifier's correction-order oracle."""

    def setUp(self) -> None:
        """Define an older return, later revision, cancellation and unrelated return."""
        self.contract = {
            "id": "returns",
            "key": ["id"],
            "columns": {"id": "VARCHAR", "revision": "BIGINT", "updated_at": "BIGINT", "amount": "BIGINT"},
            "corrections": {"revision": "revision", "updated_at": "updated_at"},
            "output": {"key": ["id"], "columns": {"id": "VARCHAR", "amount": "BIGINT"}},
        }
        self.old = ("a", 1, 100, 20)
        self.new = ("a", 2, 1, 30)
        self.cancel = ("a", 2, 2, 0)
        self.other = ("b", 1, 10, 40)
        self.case = {"expected": [("a", 0), ("b", 40)]}

    def check(self, rows: typing.Any, trusted: typing.Any, refined: typing.Any) -> None:
        """Evaluate the supplied candidate rows against the fixed correction case."""
        trial = acceptance.Trial(Path("."), "oracle", self.contract, Path("."))
        trial.raw = rows
        with (
            patch.object(acceptance, "connect"),
            patch.object(acceptance, "table_rows", side_effect=[rows, trusted, refined]),
        ):
            trial.check_result(self.case)

    def test_revision_then_time_wins_across_reorder_and_replay(self) -> None:
        """Choose the latest correction across duplicate records and reversed arrival order."""
        rows = [self.old, self.new, self.cancel, self.other, self.old]
        for ordered in (rows, list(reversed(rows))):
            self.check(ordered, [self.cancel, self.other], self.case["expected"])

    def test_incorrect_winner_and_incorrect_refined_rows_fail_separately(self) -> None:
        """Distinguish selection of the wrong trusted revision from a bad refined projection."""
        rows = [self.old, self.cancel, self.other]
        with self.assertRaisesRegex(AssertionError, "trusted rows"):
            self.check(rows, [self.old, self.other], self.case["expected"])
        with self.assertRaisesRegex(AssertionError, "refined rows"):
            self.check(rows, [self.cancel, self.other], [("a", 20), ("b", 40)])

    def test_old_tied_conflict_is_detected_even_after_newer_winner(self) -> None:
        """Detect contradictory old revisions even when a later unambiguous record supersedes them."""
        conflict = ("a", 1, 100, 25)
        with self.assertRaisesRegex(AssertionError, "key_conflict"):
            self.check([self.old, self.cancel, conflict], [self.cancel], [])

    def test_conflict_probe_preserves_key_and_both_order_fields(self) -> None:
        """Vary a fact in the conflict probe without changing its business key or ordering values."""
        changed = acceptance.conflicting_row(self.contract, self.old)
        assert changed is not None
        self.assertEqual(tuple(changed[:3]), self.old[:3])
        self.assertNotEqual(tuple(changed), self.old)
