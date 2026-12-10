# Incident delivery

The monitor records each incident transition under a stable event key. Publication inserts its payload and destinations into `DATA/alerts.sqlite3` in one transaction. A replay keeps the first payload and route selection. The dispatcher always writes one local record to the `journal` table. Read it with `SELECT event_key, payload FROM journal ORDER BY rowid`.

Set the following environment variables in the process publishing alerts and in the dispatcher. Each configured remote route receives a copy of the same incident. The database stores route names and payloads. Destination settings and credentials come from the environment at send time.

| Route | Environment settings |
|---|---|
| Email | Set `WATERMARK_ALERT_SMTP_HOST`, `WATERMARK_ALERT_EMAIL_FROM` and `WATERMARK_ALERT_EMAIL_TO` (one recipient). The default port is 587. Override with `WATERMARK_ALERT_SMTP_PORT`. The relay must support STARTTLS with a trusted certificate. For authentication, set `WATERMARK_ALERT_SMTP_USERNAME` and `WATERMARK_ALERT_SMTP_PASSWORD`. |
| Slack | Set `WATERMARK_ALERT_SLACK_WEBHOOK_URL` to an HTTPS incoming webhook for the receiving channel. |
| Microsoft Teams | Set `WATERMARK_ALERT_TEAMS_WEBHOOK_URL` to an HTTPS Teams Workflow webhook accepting an adaptive-card message. |

A failed destination remains pending. Subsequent dispatcher runs retry after five seconds, doubling the delay up to one hour. A dispatcher leases one delivery at a time for five minutes. If the process exits after sending and before recording success, a later dispatcher can send a duplicate. Every message includes the event key for correlation. Other destinations proceed independently.

To inspect outstanding deliveries, query the same database.

```sql
-- Show retry timing and the last exception class for each pending route.
SELECT event_key, route, attempts, datetime(due, 'unixepoch') AS retry_utc, error
FROM deliveries
WHERE delivered IS NULL
ORDER BY due;
```

Watermark's launcher passes these variables from the host when it creates the container. An existing container keeps its creation-time environment. The local journal works with no remote destinations configured. In the Console, choose **SLAs and file waits** in Activity Logs to see open incidents (late or failed). Select **Pending** to inspect an interval before its DAG starts, **Recovered** to review resolved breaches, or **Recent intervals** to see every state. Filter by exact product name and scope. Pages show up to 40 records in newest interval order. Older pages exclude rows first enrolled after paging began. Existing rows reflect their current state on refresh.

A checked layer persists its completion timestamp in its warehouse receipt. If a task exits between the warehouse commit and recording completion in the SLA journal, the monitor can flag a breach until replay reconciles that receipt. Replay uses the original timestamp for new receipts. Receipts created before completion timestamps were introduced use the replay observation time.
