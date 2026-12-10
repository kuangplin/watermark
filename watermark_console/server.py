"""Serve the local source explorer, bounded DuckDB previews and run evidence."""
import argparse
import hashlib
from contextlib import closing
from functools import partial
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import sqlite3
from http.client import HTTPException
from urllib.request import urlopen
from urllib.parse import parse_qs, urlsplit

import duckdb

from controller import jobs
from environment.airflow_state import recent
from harness.pipeline import reconcile_publication
from harness.telemetry import journal_for, read_events, summaries
from watermark_console.timeline import find_airflow_delivery, stage_timeline

CONSOLE = Path(__file__).resolve().parent
ROOT = CONSOLE.parent
DIRECTORIES = {".agents", "adapters", "contracts", "controller", "docs", "examples",
               "watermark_console", "factory_core", "harness", "pipelines", "tests", "environment", "scripts"}
ROOT_FILES = {"AGENTS.md", "README.md", "cli.py", "pipe", "requirements.txt", ".sqlfluff", "watermark"}
SUFFIXES = {".py", ".md", ".sql", ".json", ".csv", ".ndjson", ".yaml", ".toml"}
PAGE_SIZE = 40


def viewer_revision():
    digest = hashlib.sha256()
    for path in ("watermark.html", "assets/work-plan.js", "assets/watermark.js", "assets/watermark.css"):
        digest.update((CONSOLE / path).read_bytes())
    return digest.hexdigest()


def airflow_ready():
    """Probe the native web service inside the standalone container before embedding it."""
    try:
        with urlopen("http://127.0.0.1:8080/api/v2/monitor/health", timeout=1) as response:
            return response.status == 200
    except (OSError, HTTPException):
        return False


class Watermark:
    def __init__(self, workspace, database, journal=None):
        self.workspace = workspace.resolve()
        self.database = database.resolve()
        self.journal = journal or journal_for(self.database)
        self.state = jobs.directory(self.workspace)
        # Existing containers retain the environment from their original launch.
        self.airflow_url = os.environ.get("WATERMARK_AIRFLOW_URL", os.environ.get("LAB_AIRFLOW_URL"))

    def source(self, name):
        parts = Path(name).parts
        if not parts or name.startswith("/") or ".." in parts:
            raise ValueError("Unknown repository path")
        if name not in ROOT_FILES and (
            parts[0] not in DIRECTORIES or
            any(p.startswith(".") or p == "__pycache__" for p in parts[1:])
        ):
            raise ValueError("Unknown repository path")
        base = self.workspace if parts[0] in {"contracts", "pipelines"} else ROOT
        path = base / name
        if path.resolve() != path or not path.exists():
            raise ValueError("Repository path is unavailable")
        if path.is_file() and name not in ROOT_FILES and path.suffix not in SUFFIXES and not (
                parts[0] == "environment" and (path.suffix in {".sh", ".env"} or path.name == "Dockerfile")
                or parts[0] == "watermark_console" and path.suffix in {".html", ".js", ".css"}
                or name == "environment/Dockerfile.dockerignore" or name == "scripts/install-runtime"):
            raise ValueError("Unsupported source file")
        return path

    def tree(self, name):
        candidates = sorted(p.name for p in self.source(name).iterdir()) if name else sorted(DIRECTORIES | ROOT_FILES)
        result = []
        for item in candidates:
            child = f"{name}/{item}" if name else item
            try:
                path = self.source(child)
            except ValueError:
                continue
            result.append({"path": child, "folder": path.is_dir()})
        return sorted(result, key=lambda p: (not p["folder"], p["path"]))

    def tables(self, table, offset):
        from adapters.duckdb_analytics import quote

        if offset < 0 or offset > 2147483647:
            raise ValueError("Invalid row offset")
        result = dict(database=self.database.name, tables=[], table=None, columns=[], rows=[], offset=offset)
        if not self.database.is_file():
            return dict(result, message="Waiting for the first publication in this database.")
        with duckdb.connect(str(self.database), read_only=True, config={"enable_external_access": "false"}) as con:
            con.begin()
            tables = [r[0] for r in con.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema='main' "
                "AND table_type='BASE TABLE' ORDER BY table_name").fetchall()]
            if not tables:
                return dict(result, message="No tables in the main schema.")
            if not table:
                table = next((t for prefix in ("published_", "refined_") for t in tables if t.startswith(prefix)), tables[0])
            if table not in tables:
                raise ValueError("Unknown table")
            relation = f"main.{quote(table)}"
            schema = con.execute(f"DESCRIBE {relation}").fetchall()
            cols = [column[0] for column in schema]
            blob_indices = []
            projection = []
            for index, column in enumerate(schema):
                ident = quote(column[0])
                if column[1] == "BLOB":
                    projection.append(f"octet_length({ident}) AS {ident}")
                    blob_indices.append(index)
                else:
                    projection.append(ident)
            query = f"SELECT {', '.join(projection)} FROM {relation} LIMIT ? OFFSET ?"
            rows = con.execute(query, [PAGE_SIZE + 1, offset]).fetchall()
            preview = [list(row) for row in rows[:PAGE_SIZE]]
            for row in preview:
                for index in blob_indices:
                    if row[index] is not None:
                        row[index] = f"[{row[index]} bytes]"
            return dict(result, tables=tables, table=table, columns=cols, more=len(rows) > PAGE_SIZE,
                        rows=preview)

    def deliveries(self, run="", *, dag_id="", dag_run_id=""):
        by_dag = bool(dag_id or dag_run_id)
        if by_dag:
            if not dag_id or not dag_run_id or run:
                raise ValueError("Select a delivery UUID or an exact DAG and run ID pair")
            run = find_airflow_delivery(self.journal, self.database, dag_id, dag_run_id)
        latest = read_events(self.journal, limit=30)
        runs = summaries(latest)
        active = run if run or by_dag else (runs[0]["run"] if runs else None)
        events = [e for e in latest if e["run"] == active]
        if run and not events:
            events = read_events(self.journal, run=run)
            runs.extend(summaries(events))
        reconcile_publication(self.database, runs)
        return dict(runs=runs, run=active, events=events, timeline=stage_timeline(events, active),
                    delivery=next((e["delivery"] for e in events if e.get("delivery")), None))

    def builds(self):
        path = self.state / "jobs.sqlite"
        if not path.is_file():
            return []
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute("SELECT id,pipeline,status,attempts,installed,detail FROM jobs ORDER BY rowid DESC LIMIT 12")
            result = []
            for row in rows:
                item = dict(row)
                item["receipts"] = []
                for i in range(row["attempts"] + 1):
                    receipt = self.state / row["id"] / f"receipt-{i}.json"
                    if receipt.is_file():
                        r = json.loads(receipt.read_text())
                        item["receipts"].append(dict(attempt=i, passed=r["passed"], failed=r.get("failed"),
                                                     checks=r["checks"], missing=r.get("missing_modules", [])))
                item["detail"] = item["detail"][:500] if item["status"] in {"blocked", "needs_input"} else ""
                result.append(item)
            return result


class Handler(BaseHTTPRequestHandler):
    def __init__(self, *args, watermark, **kwargs):
        self.watermark = watermark
        super().__init__(*args, **kwargs)

    def send_content(self, content, mime, status=200):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(content)

    def send_json(self, value, status=200):
        self.send_content(json.dumps(value, default=str, allow_nan=False).encode(), "application/json", status)

    def do_GET(self):
        if self.headers.get("Host", "").split(":")[0] not in {"localhost", "127.0.0.1"}:
            self.send_error(HTTPStatus.FORBIDDEN)
            return
        url = urlsplit(self.path)
        query = parse_qs(url.query)
        path = query.get("path", [""])[0]
        try:
            if url.path == "/api/viewer-revision":
                self.send_json(viewer_revision())
            elif url.path == "/api/watermark":
                self.send_json({"airflow": self.watermark.airflow_url, "database": self.watermark.database.name})
            elif url.path == "/api/airflow":
                address = self.watermark.airflow_url
                ready = bool(address) and airflow_ready()
                runs = recent(os.environ["AIRFLOW_HOME"]) if ready else []
                self.send_json({"url": address, "ready": ready, "runs": runs})
            elif url.path == "/api/tree":
                self.send_json(self.watermark.tree(path))
            elif url.path == "/api/source":
                self.send_content(self.watermark.source(path).read_bytes(), "text/plain; charset=utf-8")
            elif url.path == "/api/database":
                self.send_json(self.watermark.tables(query.get("table", [""])[0], int(query.get("offset", ["0"])[0])))
            elif url.path == "/api/deliveries":
                self.send_json(self.watermark.deliveries(query.get("run", [""])[0],
                                                         dag_id=query.get("dag_id", [""])[0],
                                                         dag_run_id=query.get("dag_run_id", [""])[0]))
            elif url.path == "/api/builds":
                self.send_json(self.watermark.builds())
            elif url.path in {"/", "/repo-explorer.html"}:
                self.send_response(HTTPStatus.TEMPORARY_REDIRECT)
                self.send_header("Location", "/watermark" + ("?" + url.query if url.query else ""))
                self.send_header("Content-Length", "0")
                self.end_headers()
            elif url.path in {"/watermark", "/assets/markdown-it/markdown-it.umd.min.js",
                              "/assets/watermark.js", "/assets/work-plan.js", "/assets/watermark.css"}:
                asset = CONSOLE / ("watermark.html" if url.path == "/watermark" else url.path.lstrip("/"))
                content = asset.read_bytes()
                if asset.name == "watermark.html":
                    content = content.replace(b"__WATERMARK_VIEWER_REVISION__", viewer_revision().encode())
                self.send_content(content, mimetypes.guess_type(asset.name)[0] or "text/plain")
            else:
                self.send_error(HTTPStatus.NOT_FOUND)
        except (OSError, sqlite3.Error, duckdb.Error) as exc:
            self.send_json({"error": f"Local data unavailable: {exc}"}, 503)
        except (ValueError, KeyError) as exc:
            self.send_json({"error": str(exc)}, 400)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--workspace", default=ROOT, type=Path)
    parser.add_argument("--journal", type=Path)
    parser.add_argument("--bind", choices=["127.0.0.1", "0.0.0.0"], default="127.0.0.1")
    parser.add_argument("--port", type=int, default=58173)
    args = parser.parse_args()
    watermark = Watermark(args.workspace, args.database, args.journal)
    with ThreadingHTTPServer((args.bind, args.port), partial(Handler, watermark=watermark)) as server:
        print(f"Watermark: http://127.0.0.1:{server.server_port}/watermark", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
