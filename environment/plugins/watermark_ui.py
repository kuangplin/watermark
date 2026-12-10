"""Mount the Watermark run-selection reporter on Airflow's supported base UI extension."""

from __future__ import annotations

import json
import os
from pathlib import Path

from airflow.plugins_manager import AirflowPlugin
from fastapi import FastAPI
from fastapi.responses import Response

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@app.get("/reporter.js", include_in_schema=False)
def reporter() -> Response:
    """Serve the local UI bundle with the launcher's configured loopback console port."""
    port = int(os.environ.get("WATERMARK_CONSOLE_PORT", "58175"))
    if not 1 <= port <= 65535:
        raise ValueError("Invalid Watermark Console port")
    source = Path(__file__).with_name("reporter.js").read_text()
    return Response(
        source.replace("__CONSOLE_PORT__", json.dumps(str(port))),
        media_type="application/javascript",
        headers={"Cache-Control": "no-store"},
    )


class WatermarkRunSelection(AirflowPlugin):
    """Report the active DAG run to the local console when the native UI is embedded."""

    name = "watermark_run_selection"
    fastapi_apps = [{"app": app, "url_prefix": "/watermark-ui", "name": name}]
    react_apps = [{"name": "WatermarkRunReporter", "destination": "base", "bundle_url": "/watermark-ui/reporter.js"}]
