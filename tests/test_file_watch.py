"""Exercise the scheduled inbox with a controlled clock and real atomic renames."""

from __future__ import annotations

import typing
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from pipelines.common import release


class FileWatchTests(unittest.TestCase):
    """Check durable capture, threshold decisions, and isolation across intervals."""

    def setUp(self) -> None:
        """Prepare a producer directory and hourly UTC clock."""
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = Path(folder.name)
        self.inbox = self.data / "inbox/equipment"
        self.inbox.mkdir(parents=True)
        self.end = datetime(2026, 12, 10, tzinfo=timezone.utc)
        self.watch = {"pattern": "feed-%Y%m%d%H.csv", "deadline_seconds": 60}

    def observe(self, seconds: int = 0) -> typing.Any:
        """Inspect an interval using the same operation as the scheduler."""
        return release.observe_file(
            self.data,
            "equipment",
            self.end,
            self.watch,
            now=self.end + timedelta(seconds=seconds),
        )

    def test_late_capture_pins_original_bytes(self) -> None:
        """Ignore staging files and preserve the first complete bytes through replacements."""
        part = self.inbox / "feed.tmp"
        part.write_bytes(b"original")
        self.assertTrue(hasattr(release, "observe_file"), "raw scheduler needs an interval observer")
        self.assertIsNone(self.observe(60))
        target = self.inbox / "feed-2026121000.csv"
        part.rename(target)
        self.assertEqual(self.observe(70), b"original")
        target.unlink()
        self.assertEqual(self.observe(80), b"original")

    def test_hard_cutoff_is_terminal(self) -> None:
        """Fail a missing file at the threshold and preserve the decision across retries."""
        self.watch["on_late"] = "fail"
        with self.assertRaises(TimeoutError):
            self.observe(60)
        (self.inbox / "feed-2026121000.csv").write_bytes(b"late")
        with self.assertRaises(TimeoutError):
            self.observe(61)

    def test_boundary_arrival_is_eligible(self) -> None:
        """Accept the final file if first observed exactly at the hard cutoff."""
        self.watch["on_late"] = "fail"
        (self.inbox / "feed-2026121000.csv").write_bytes(b"")
        self.assertEqual(self.observe(60), b"")

    def test_release_waits_then_hands_off_original_interval(self) -> None:
        """Retry a real verified watched release and follow its pinned bytes through refined."""
        import json
        from shutil import copytree
        from unittest.mock import patch

        from pipelines.common.file_watch import FilePending

        example = self.data / "example"
        copytree(release.ROOT / "demo/equipment", example)
        layer = example / "pipelines/raw/equipment/layer.yaml"
        layer.write_text(layer.read_text() + "file_watch:\n  pattern: feed-%Y%m%d%H.csv\n  deadline_seconds: 60\n")
        manifest, contents = release.capture(example / "contracts/equipment/contract.yaml", example, None)
        self.assertEqual((json.loads(manifest)["input_mode"], contents), ("watched_file", b""))
        release.publish(self.data, "equipment_raw", manifest, contents)
        self.assertIn("file_watch=", (self.data / "airflow-dags/equipment_raw.py").read_text())
        args = self.data, "equipment", "raw", "scheduled"
        with self.assertRaises(FilePending):
            release.run_product(*args, 1, interval_end=self.end)
        path = self.inbox / "feed-2026121000.csv"
        path.write_bytes((example / "input.csv").read_bytes())
        with patch("pipelines.common.completion.mark_complete") as mark:
            mark.side_effect = RuntimeError("interrupted after commit")
            with self.assertRaisesRegex(RuntimeError, "interrupted after commit"):
                release.run_product(*args, 1, interval_end=self.end)
            first_commit = mark.call_args.kwargs.get("now")
            self.assertIsNotNone(first_commit, "marker must use the durable commit timestamp")
            mark.side_effect = None
            token = release.run_product(*args, 2, interval_end=self.end)
            self.assertEqual(mark.call_args.kwargs["now"], first_commit)
            path.unlink()
            self.assertEqual(release.run_product(*args, 2, interval_end=self.end), token)
            self.assertEqual(token["interval_end"], self.end.isoformat())
            for stage in ("trusted", "refined"):
                release.run_product(
                    self.data,
                    "equipment",
                    stage,
                    "watermark__" + token["delivery"],
                    1,
                    token,
                )
                self.assertEqual(mark.call_args.args, (self.data, "equipment", self.end, stage))

    def test_inaccessible_inbox_is_distinct_from_missing(self) -> None:
        """Refuse a product directory redirected outside the inbox."""
        outside = self.data / "elsewhere"
        outside.mkdir()
        (outside / "feed-2026121000.csv").write_bytes(b"wrong")
        self.inbox.rmdir()
        self.inbox.symlink_to(outside, target_is_directory=True)
        with self.assertRaises(OSError):
            self.observe(0)
