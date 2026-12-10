"""Deliver incidents to a local recording, SMTP relay or HTTPS webhook."""

from __future__ import annotations

import json
import os
import smtplib
import ssl
import typing
from email.message import EmailMessage
from functools import partial
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .outbox import connection
from .ports import AlertPort


def configured_routes() -> list[str]:
    """Always record locally and enroll remote routes configured at publication."""
    routes = ["journal"]
    for name, setting in (("email", "SMTP_HOST"), ("slack", "SLACK_WEBHOOK_URL"), ("teams", "TEAMS_WEBHOOK_URL")):
        if os.getenv("WATERMARK_ALERT_" + setting):
            routes.append(name)
    return routes


def record(data: Path, key: str, payload: dict[str, typing.Any]) -> None:
    """Keep one durable journal entry per incident across dispatcher restarts."""
    with connection(data) as db:
        db.execute("INSERT OR IGNORE INTO journal VALUES (?,?)", (key, json.dumps(payload)))


def message(key: str, payload: typing.Mapping[str, typing.Any]) -> str:
    """Render a stable incident identity and structured diagnostic fields."""
    return f"Watermark alert {key}\n{json.dumps(payload, sort_keys=True, ensure_ascii=False)}"


def email(key: str, payload: dict[str, typing.Any]) -> None:
    """Send one plain-text incident to the configured SMTP recipient."""
    env = os.environ
    msg = EmailMessage()
    msg["Subject"] = "Watermark incident"
    msg["From"] = env["WATERMARK_ALERT_EMAIL_FROM"]
    msg["To"] = env["WATERMARK_ALERT_EMAIL_TO"]
    msg.set_content(message(key, payload))
    with smtplib.SMTP(
        env["WATERMARK_ALERT_SMTP_HOST"], int(env.get("WATERMARK_ALERT_SMTP_PORT", "587")), timeout=10
    ) as smtp:
        smtp.ehlo()
        smtp.starttls(context=ssl.create_default_context())
        smtp.ehlo()
        if username := env.get("WATERMARK_ALERT_SMTP_USERNAME"):
            smtp.login(username, env["WATERMARK_ALERT_SMTP_PASSWORD"])
        if smtp.send_message(msg):
            raise RuntimeError("SMTP refused recipient")


class NoRedirect(HTTPRedirectHandler):
    """Keep webhook content at its configured destination."""

    def redirect_request(self, *args: object) -> None:
        """Report redirects as failures so operators can update the destination."""
        return None


def webhook(route: str, key: str, payload: dict[str, typing.Any]) -> None:
    """POST a Slack text message or Teams workflow adaptive card."""
    url = os.environ[f"WATERMARK_ALERT_{route.upper()}_WEBHOOK_URL"]
    if urlsplit(url).scheme != "https":
        raise ValueError("HTTPS is required")
    text = message(key, payload)
    body: dict[str, object] = {"text": text}
    if route == "teams":
        body = {
            "type": "message",
            "attachments": [
                {
                    "contentType": "application/vnd.microsoft.card.adaptive",
                    "content": {
                        "type": "AdaptiveCard",
                        "version": "1.2",
                        "body": [{"type": "TextBlock", "text": text, "wrap": True}],
                    },
                }
            ],
        }
    req = Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with build_opener(NoRedirect()).open(req, timeout=10) as response:
        if not 200 <= response.status < 300:
            raise RuntimeError("Webhook delivery failed")


def senders(data: Path) -> dict[str, AlertPort]:
    """Bind infrastructure dependencies at dispatcher startup."""
    return {
        "journal": partial(record, data),
        "email": email,
        "slack": partial(webhook, "slack"),
        "teams": partial(webhook, "teams"),
    }
