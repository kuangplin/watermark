"""Exercise incident delivery without contacting external destinations."""

from __future__ import annotations

import json
import sqlite3
import tempfile
import typing
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from watermark_alerts import dispatch, publish


class AlertTests(unittest.TestCase):
    """Verify durable routing, retries and idempotent reporting."""

    def test_duplicate_reports_and_concurrent_dispatch(self) -> None:
        """Only one journal delivery should result from replay and overlap."""
        with tempfile.TemporaryDirectory() as root, patch.dict("os.environ", {}, clear=True):
            data = Path(root)
            for _ in range(2):
                publish(data, "incident", {"stage": "raw"})
            with ThreadPoolExecutor(2) as pool:
                list(pool.map(dispatch, [data, data]))
            with sqlite3.connect(data / "alerts.sqlite3") as db:
                rows = db.execute("SELECT event_key,payload FROM journal").fetchall()
            self.assertEqual([(key, json.loads(value)) for key, value in rows], [("incident", {"stage": "raw"})])

    def test_retry_preserves_independent_route_success(self) -> None:
        """A failing Slack request can be replayed without resending email or Teams."""
        from unittest.mock import MagicMock

        from watermark_alerts import adapters

        config = {
            "WATERMARK_ALERT_SMTP_HOST": "mail.invalid",
            "WATERMARK_ALERT_EMAIL_FROM": "wm@example.invalid",
            "WATERMARK_ALERT_EMAIL_TO": "oncall@example.invalid",
            "WATERMARK_ALERT_SLACK_WEBHOOK_URL": "https://slack.invalid/private-token",
            "WATERMARK_ALERT_TEAMS_WEBHOOK_URL": "https://teams.invalid/private-token",
        }
        received = []

        def post(request: typing.Any, timeout: typing.Any) -> typing.Any:
            """Record webhook requests and reject the first Slack attempt."""
            received.append((request.host, json.loads(request.data)))
            if request.host == "slack.invalid" and len(received) == 1:
                raise OSError(request.full_url)
            response = MagicMock()
            response.__enter__.return_value.status = 202
            return response

        with (
            tempfile.TemporaryDirectory() as root,
            patch.dict("os.environ", config, clear=True),
            patch.object(adapters.smtplib, "SMTP") as mail,
            patch.object(adapters, "build_opener") as opener,
        ):
            smtp = mail.return_value.__enter__.return_value
            smtp.send_message.return_value = {}
            opener.return_value.open.side_effect = post
            data = Path(root)
            publish(data, "sla-1", {"state": "late"})
            self.assertEqual(dispatch(data), {"failed": 1, "delivered": 3})
            smtp.starttls.assert_called_once()
            self.assertIn("sla-1", smtp.send_message.call_args.args[0].get_content())
            self.assertIn("sla-1", received[0][1]["text"])
            self.assertIn("sla-1", received[1][1]["attachments"][0]["content"]["body"][0]["text"])
            with sqlite3.connect(data / "alerts.sqlite3") as db:
                self.assertEqual(
                    db.execute("SELECT error FROM deliveries WHERE route='slack'").fetchone(), ("OSError",)
                )
                db.execute("UPDATE deliveries SET due=0 WHERE route='slack'")
            self.assertEqual(dispatch(data), {"failed": 0, "delivered": 1})
            self.assertEqual(smtp.send_message.call_count, 1)

    def test_abandoned_lease_reclaims_after_deadline(self) -> None:
        """Simulate a crash between the journal write and delivery acknowledgment."""
        from watermark_alerts import adapters, outbox

        with tempfile.TemporaryDirectory() as root, patch.dict("os.environ", {}, clear=True):
            data = Path(root)
            publish(data, "original", {"transition": "late"})
            lease = outbox.claim(data)
            assert lease is not None
            key, _, payload, _, _ = lease
            adapters.record(data, key, payload)
            self.assertEqual(dispatch(data), {"delivered": 0, "failed": 0})
            with sqlite3.connect(data / "alerts.sqlite3") as db:
                db.execute("UPDATE deliveries SET due=0")
            self.assertEqual(dispatch(data), {"delivered": 1, "failed": 0})
            with sqlite3.connect(data / "alerts.sqlite3") as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM journal").fetchone(), (1,))
                self.assertEqual(db.execute("SELECT attempts FROM deliveries").fetchone(), (2,))
