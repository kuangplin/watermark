# watermark_console

Source browsing, data inspection and delivery observability.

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
