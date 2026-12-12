# watermark_console

Source browsing, data inspection and delivery observability.

## Trace one delivery in Activity logs

1. Select a delivery. In [watermark.js](assets/watermark.js), `refresh` requests `/api/deliveries` with the run ID. The URL retains that selection when the page reloads.
2. Follow `Handler.do_GET` to `Watermark.deliveries` in [server.py](server.py). It reads journal events and looks for the receipt that matches the selected revision.
3. Open [timeline.py](timeline.py) at `stage_timeline`. One delivery shares a run ID across stages. Each new attempt has its own execution ID, so a retry can appear beside the failure it resolved.
4. Back in `watermark.js`, follow `renderDeliveries` → `stageTimeline` → `attemptCard`. Expanding DAG task logs loads pages for that run and execution. Open **All events** to inspect the underlying records.

For a live outbox, `pollSummary` shows the most recent product poll above the selected delivery. Compare the captured, published and confirmed cursors. Read times belong to the published batch. The [field guide](../docs/operations.md#read-an-incremental-report-status) explains clock origins and missing evidence.

[watermark.html](watermark.html) defines the shared DOM and URL helpers before loading the activity and work plan scripts. [watermark.css](assets/watermark.css) owns the layout and theme.

## Directory map

| Entry | Purpose |
|---|---|
| [assets/](assets/) | Client-side controls, styles and the bundled Markdown renderer. |
| [__init__.py](__init__.py) | Watermark Console, the read-only workspace and operations UI. |
| [__main__.py](__main__.py) | Start the standalone console using the selected workspace and warehouse. |
| [inputs.py](inputs.py) | Bounded source data previews for the local Watermark Console. |
| [server.py](server.py) | Serve the local source explorer, bounded DuckDB previews and run evidence. |
| [timeline.py](timeline.py) | Read delivery traces by exact identity and assemble stage executions in journal order. |
| [watermark.html](watermark.html) | Console layout, source navigation and rendered file previews. |
