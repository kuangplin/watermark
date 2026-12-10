"""Deadline and recovery evidence for scheduled deliveries independent of Airflow tasks."""

from __future__ import annotations

import tempfile
import typing
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, TypedDict
from unittest.mock import Mock

from pipelines.common import sla_monitor
from pipelines.common.completion import mark_complete


class ReleaseFixture(TypedDict):
    """Fields used by the scheduler test release."""

    pipeline: str
    version: int
    files: dict[str, str]


class MonitorTests(unittest.TestCase):
    """Use an isolated database and clock across polls and simulated process restarts."""

    def setUp(self) -> None:
        """Declare hourly input and three independent deadline rules."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = Path(folder.name)
        self.end = datetime(2026, 1, 1, 12, tzinfo=timezone.utc)
        files = {"contracts/orders/contract.yaml": "sla: {deadline_seconds: 60}"}
        for scope in ("raw", "trusted", "refined"):
            contents = "sla: {deadline_seconds: 30}"
            if scope == "raw":
                contents += "\nschedule: {cron: '0 * * * *', timezone: UTC}"
            files[f"pipelines/{scope}/orders/layer.yaml"] = contents
        self.active: dict[str, ReleaseFixture] = {"orders_raw": {"pipeline": "orders", "version": 4, "files": files}}
        self.events: dict[str, dict[str, Any]] = {}

    def test_status_pages_bound_history_and_exclude_later_insertions(self) -> None:
        """Walk equal interval keys across pages while a new historical row arrives."""
        with sla_monitor.connect(self.data) as con:
            con.executemany(
                "INSERT INTO expectations(product, interval_end, scope, deadline, state) VALUES(?,?,?,?,?)",
                [
                    ("orders", self.end.isoformat(), scope, self.end.isoformat(), state)
                    for scope, state in (
                        ("raw", "late"),
                        ("trusted", "failed"),
                        ("refined", "on_time"),
                    )
                ],
            )
        page = sla_monitor.status_page(self.data, limit=1)
        self.assertEqual(len(page["rows"]), 1)
        first = page["rows"][0]["scope"]
        with sla_monitor.connect(self.data) as con:
            con.execute(
                "INSERT INTO expectations(product,interval_end,scope,deadline,state) VALUES (?,?,?,?,?)",
                ("orders", "2020", "file", "2020", "late"),
            )
        second = sla_monitor.status_page(self.data, cursor=page["next_cursor"], limit=1)
        self.assertEqual({first, second["rows"][0]["scope"]}, {"raw", "trusted"})
        self.assertIsNone(second["next_cursor"])
        recent = sla_monitor.status_page(self.data, state="recent", product="orders", scope="refined")
        self.assertEqual([r["state"] for r in recent["rows"]], ["on_time"])
        for options in (
            {"limit": 0},
            {"limit": 201},
            {"state": "invalid"},
            {"cursor": "oops"},
            {"state": "recent", "cursor": page["next_cursor"]},
        ):
            with self.assertRaises(ValueError):
                sla_monitor.status_page(self.data, **options)

    def poll(self, seconds: typing.Any, **kwargs: typing.Any) -> None:
        """Reopen the monitor against its durable cursor with the injected clock."""
        sla_monitor.tick(
            self.data,
            self.end + timedelta(seconds=seconds),
            self.active,
            publish=kwargs.pop("publish", lambda data, key, event: self.events.__setitem__(key, event)),
            observe=kwargs.pop("observe", Mock()),
            **kwargs,
        )

    def test_corrupt_catalog_receipt_preserves_healthy_monitoring(self) -> None:
        """Skip only the corrupt package while strict catalog readers still report its failure."""
        import json
        import sqlite3
        from contextlib import closing

        from pipelines.common.release import CATALOG, current_releases, digest

        healthy = json.dumps(self.active["orders_raw"]).encode()
        release_id = digest(healthy)
        with closing(sqlite3.connect(self.data / CATALOG)) as con, con:
            con.executescript("CREATE TABLE active(dag,release_id); CREATE TABLE releases(id,manifest,receipt);")
            con.executemany("INSERT INTO active VALUES (?,?)", [("broken_raw", "broken"), ("orders_raw", release_id)])
            con.executemany(
                "INSERT INTO releases VALUES (?,?,?)",
                [
                    ("broken", b"{}", "invalid"),
                    (release_id, healthy, json.dumps({"release_id": release_id, "passed": True})),
                ],
            )
        with self.assertRaises(ValueError):
            current_releases(self.data)
        with self.assertLogs(level="ERROR") as captured:
            sla_monitor.tick(self.data, self.end, publish=Mock(), observe=Mock())
        self.assertIn("broken_raw", " ".join(captured.output))
        self.assertEqual({row["product"] for row in sla_monitor.status(self.data)}, {"orders"})

    def test_invalid_pinned_file_policy_does_not_block_neighbors(self) -> None:
        """Keep monitoring healthy intervals when a previously enrolled file policy is malformed."""
        self.poll(0)
        from contextlib import closing

        from pipelines.common.file_watch import arrival_time

        with closing(sla_monitor.connect(self.data)) as con, con:
            con.execute(
                "INSERT INTO expectations(product,interval_end,scope,deadline,watch) VALUES (?,?,?,?,?)",
                ("legacy", self.end.isoformat(), "file", self.end.isoformat(), "{}"),
            )
        with self.assertLogs(level="ERROR") as captured:
            self.poll(60, observe=arrival_time)
        self.assertIn("legacy", " ".join(captured.output))
        self.assertEqual({event["product"] for event in self.events.values()}, {"orders"})

    def test_invalid_historical_release_does_not_hide_healthy_deadlines(self) -> None:
        """Enroll a healthy product even when an earlier active release cannot be parsed."""
        self.active = {
            "broken_raw": {"version": 4, "pipeline": "broken", "files": {}},
            **self.active,
        }
        with self.assertLogs(level="ERROR") as captured:
            self.poll(60)
        self.assertIn("broken_raw", " ".join(captured.output))
        self.assertEqual({event["product"] for event in self.events.values()}, {"orders"})

    def test_restart_recovers_missed_intervals_and_commits(self) -> None:
        """Detect a stalled trusted handoff, then retain both breach and recovery evidence."""
        self.poll(0)
        mark_complete(self.data, "orders", self.end, "raw", now=self.end)
        self.poll(30)
        rows = {r["scope"]: r for r in sla_monitor.status(self.data)}
        self.assertEqual(rows["raw"]["state"], "on_time")
        self.assertEqual(rows["trusted"]["state"], "late")
        self.assertEqual(rows["product"]["state"], "pending")
        mark_complete(
            self.data,
            "orders",
            self.end,
            "trusted",
            now=self.end + timedelta(seconds=32),
        )
        self.poll(7200)
        self.assertEqual(len(sla_monitor.status(self.data)), 12)
        self.assertEqual(
            sorted(
                e["state"]
                for e in self.events.values()
                if e["scope"] == "trusted" and e["interval_end"] == self.end.isoformat()
            ),
            ["late", "recovered"],
        )

    def test_late_completion_before_first_poll_and_event_retry(self) -> None:
        """A delayed poll still observes a breach and retries durable publication."""
        mark_complete(
            self.data,
            "orders",
            self.end,
            "refined",
            now=self.end + timedelta(seconds=61),
        )
        with self.assertLogs(level="ERROR"):
            self.poll(70, publish=Mock(side_effect=OSError("unavailable")))
        with ThreadPoolExecutor(2) as workers:
            list(workers.map(self.poll, [70, 70]))
        product = [e["state"] for e in self.events.values() if e["scope"] == "product"]
        self.assertEqual(sorted(product), ["late", "recovered"])

    def test_file_cutoff_and_recovery(self) -> None:
        """An absent file alerts at the exact cutoff and wait mode recovers once."""
        from pipelines.common.file_watch import arrival_time

        files = self.active["orders_raw"]["files"]
        raw = "pipelines/raw/orders/layer.yaml"
        files[raw] += "\nfile_watch: {pattern: '%H.csv', deadline_seconds: 5}"
        self.poll(5, observe=arrival_time)
        inbox = self.data / "inbox" / "orders"
        inbox.mkdir(parents=True)
        (inbox / "12.csv").write_text("landed")
        self.poll(6, observe=arrival_time)
        (inbox / "12.csv").unlink()
        self.poll(7, observe=arrival_time)
        self.assertEqual(
            [e["state"] for e in self.events.values() if e["scope"] == "file"],
            ["late", "recovered"],
        )
        files[raw] = files[raw].replace("deadline_seconds: 5}", "deadline_seconds: 5, on_late: fail}")
        self.poll(3605, observe=arrival_time)
        (inbox / "13.csv").write_text("too late")
        self.poll(3606, observe=arrival_time)
        row = next(r for r in sla_monitor.status(self.data) if r["scope"] == "file")
        self.assertEqual(row["state"], "failed")
        self.assertIsNone(row["completed_at"])

    def test_boundaries_use_local_time_and_preserve_both_repeated_hours(self) -> None:
        """Daily deadlines follow the local clock and hourly schedules survive folds."""
        schedule = {"cron": "0 8 * * *", "timezone": "America/New_York"}
        before = datetime(2026, 3, 7, 13, tzinfo=timezone.utc)
        self.assertEqual(sla_monitor.boundary(schedule, before, True), before + timedelta(hours=23))
        schedule["cron"] = "0 * * * *"
        before = datetime(2026, 11, 1, 5, tzinfo=timezone.utc)
        self.assertEqual(sla_monitor.boundary(schedule, before, True), before + timedelta(hours=1))
