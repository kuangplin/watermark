"""The operator command displays recorded capture evidence without polling the source."""

import unittest
from unittest.mock import patch

import cli


class FeedCommandTests(unittest.TestCase):
    """Check the feed status command against persisted capture evidence."""

    def test_status_returns_the_same_evidence_as_the_capture_journal(self) -> None:
        """Return the checkpoint and health observations recorded for the selected pipeline."""
        evidence = {"checkpoint": 12, "backlog": 3}
        args = ["pipe", "feed-status", "returns", "--database", "store.duckdb"]
        with patch("sys.argv", args), patch("cli.emit") as emit:
            options = cli.parser().parse_args()
            with patch("pipelines.common.incremental.incremental_status", return_value=evidence) as read:
                self.assertEqual(cli.main(), 0)
                read.assert_called_once_with(options.database.resolve(), "returns")
                emit.assert_called_once_with(evidence)
