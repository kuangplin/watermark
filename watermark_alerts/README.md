# watermark_alerts

Incident publication, persistent delivery and notification adapters.

## Directory map

| Entry | Purpose |
|---|---|
| [__init__.py](__init__.py) | Compose the incident outbox and environment-selected delivery adapters. |
| [adapters.py](adapters.py) | Deliver incidents to a local recording, SMTP relay or HTTPS webhook. |
| [outbox.py](outbox.py) | Persist event identities and independently leased destination deliveries. |
| [ports.py](ports.py) | Define the delivery boundary used by the incident dispatcher. |
