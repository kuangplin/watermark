"""Serve the local source explorer, bounded DuckDB previews and run evidence."""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import mimetypes
import os
import re
import sqlite3
import subprocess
import typing
from contextlib import closing
from functools import partial
from http import HTTPStatus
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen

import duckdb

from controller import jobs
from harness.pipeline import reconcile_publication
from harness.telemetry import journal_for, read_events, summaries
from pipelines.common.airflow_state import recent
from watermark_console import inputs
from watermark_console.timeline import find_airflow_delivery, stage_timeline

CONSOLE = Path(__file__).resolve().parent
ROOT = CONSOLE.parent
PAGE_SIZE = 40


def source_outline(source: str | bytes) -> list[tuple[str, int, int]]:
    """Index Python classes and functions in lexical order without executing the file."""
    try:
        root = ast.parse(source)
    except SyntaxError:
        return []
    symbols: list[tuple[str, int, int]] = []

    def visit(node: ast.AST, depth: int) -> None:
        """Keep nesting depth for declarations inside classes and functions."""
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            symbols.append((node.name, node.lineno, depth))
            depth += 1
        for child in ast.iter_child_nodes(node):
            visit(child, depth)

    visit(root, 0)
    return symbols


def viewer_revision() -> str:
    """Fingerprint the assets used by the running console."""
    digest = hashlib.sha256()
    for asset in [CONSOLE / "watermark.html", *sorted((CONSOLE / "assets").rglob("*"))]:
        if asset.suffix in {".js", ".css", ".html"} and asset.is_file():
            stat = asset.stat()
            digest.update(f"{asset.relative_to(CONSOLE)}:{stat.st_size}:{stat.st_mtime_ns}:{stat.st_ctime_ns}".encode())
    return digest.hexdigest()


def airflow_ready() -> bool:
    """Probe the native web service inside the standalone container before embedding it."""
    try:
        with urlopen("http://127.0.0.1:8080/api/v2/monitor/health", timeout=1) as response:
            return response.status == 200
    except (OSError, HTTPException):
        return False


class Watermark:
    """Read local workspace, warehouse and execution evidence for the console."""

    def __init__(self, workspace: Path, database: Path, journal: typing.Any = None, sources: typing.Any = ()) -> None:
        """Resolve workspace inputs and bind local inspection stores."""
        self.sources = tuple(Path(path).absolute() for path in sources)
        self.source_data = Path(os.environ["WATERMARK_DATA"]) if "WATERMARK_DATA" in os.environ else None
        self.workspace = workspace.resolve()
        self.database = database.resolve()
        self.journal = journal or journal_for(self.database)
        self.state = jobs.directory(self.workspace)
        # Existing containers retain the environment from their original launch.
        self.airflow_url = os.environ.get("WATERMARK_AIRFLOW_URL", os.environ.get("LAB_AIRFLOW_URL"))

    def checkout_paths(self) -> set[Path]:
        """Index tracked and nonignored working files, including local Markdown work plans."""
        listing = subprocess.run(
            [
                "git",
                "-C",
                str(ROOT),
                "ls-files",
                "--cached",
                "--others",
                "--exclude-standard",
                "-z",
            ],
            check=True,
            capture_output=True,
        )
        files = {Path(os.fsdecode(name)) for name in listing.stdout.split(b"\0") if name}
        files.update(path.relative_to(ROOT) for path in (ROOT / "docs/plans").glob("*.md"))
        return files | {parent for path in files for parent in path.parents}

    def visible_paths(self, name: str | Path, checkout: typing.Collection[Path]) -> list[Path]:
        """Resolve overlay and checkout entries without traversing links or private Git metadata."""
        rel = Path(name)
        if rel.is_absolute() or ".." in rel.parts or ".git" in rel.parts:
            return []
        roots = []
        if rel.parts[:1] in {("contracts",), ("pipelines",)} and rel.parts[:2] != (
            "pipelines",
            "common",
        ):
            roots.append(self.workspace)
        if rel in checkout:
            roots.append(ROOT)
        return [
            root / rel
            for root in roots
            if (root / rel).resolve() == root / rel and ((root / rel).is_file() or (root / rel).is_dir())
        ]

    def source(self, name: str) -> Path:
        """Open the same visible file that the tree lists."""
        paths = self.visible_paths(name, self.checkout_paths())
        if not name or not paths:
            raise ValueError("Repository path is unavailable")
        return paths[0]

    def tree(self, name: str) -> list[dict[str, str | bool]]:
        """Merge checkout entries with installed product files for the selected folder."""
        checkout = self.checkout_paths()
        parent = Path(name)
        children = {path for path in checkout if path.parent == parent and path != parent}
        if not name:
            children.update([Path("contracts"), Path("pipelines")])
        else:
            paths = self.visible_paths(name, checkout)
            if not paths or not paths[0].is_dir():
                raise ValueError("Repository directory is unavailable")
            if paths[0] == self.workspace / parent and self.workspace != ROOT:
                children.update(
                    parent / item.name
                    for item in paths[0].iterdir()
                    if not item.name.startswith(".") and item.name != "__pycache__"
                )
        result: list[dict[str, str | bool]] = []
        for child in children:
            paths = self.visible_paths(str(child), checkout)
            if paths:
                result.append({"path": str(child), "folder": paths[0].is_dir()})
        return sorted(result, key=lambda item: (not item["folder"], item["path"]))

    def plans(self) -> dict[str, str]:
        """Return the readable work plans and their text in one consistent picker snapshot."""
        directory = ROOT / "docs/plans"
        result: dict[str, str] = {}
        if directory.resolve() != directory:
            return result
        for path in sorted(directory.glob("*.md")):
            if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", path.stem) or path.is_symlink() or not path.is_file():
                continue
            try:
                result[path.stem] = path.read_text(encoding="utf-8")
            except (OSError, UnicodeError):
                continue
        return result

    def inputs(self, selected: str | None, table: str | None) -> dict[str, typing.Any]:
        """Preview an explicit source or the selected scheduled product's input."""
        return inputs.preview(self.source_data, self.sources, selected, table)

    def tables(self, table: str, offset: int) -> dict[str, typing.Any]:
        """Read warehouse metadata and a bounded page of selected rows."""
        from adapters.duckdb_analytics import connect, quote

        if offset < 0 or offset > 2147483647:
            raise ValueError("Invalid row offset")
        result: dict[str, typing.Any] = dict(
            database=self.database.name,
            tables=[],
            table=None,
            columns=[],
            rows=[],
            offset=offset,
        )
        if not self.database.is_file():
            return dict(result, message="Waiting for the first publication in this database.")
        with connect(self.database, read_only=True) as con:
            con.begin()
            tables = [
                r[0]
                for r in con.execute(
                    "SELECT table_name FROM information_schema.tables WHERE table_schema='main' "
                    "AND table_type='BASE TABLE' ORDER BY table_name"
                ).fetchall()
            ]
            if not tables:
                return dict(result, message="No tables in the main schema.")
            if not table:
                table = next((t for t in tables if t.startswith("refined_")), tables[0])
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
            return dict(
                result,
                tables=tables,
                table=table,
                columns=cols,
                more=len(rows) > PAGE_SIZE,
                rows=preview,
            )

    def deliveries(self, run: str | None = "", *, dag_id: str = "", dag_run_id: str = "") -> dict[str, typing.Any]:
        """Look up delivery evidence by run or Airflow task identity."""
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
        from pipelines.common.incremental import incremental_status

        product = next((r["pipeline"] for r in runs if r["run"] == active), None)
        if not product and by_dag:
            product = dag_id.rpartition("_")[0]
        health = incremental_status(self.database, product) if product else {}
        feed = health if health and health["status"] != "never_polled" else None
        return dict(
            runs=runs,
            run=active,
            events=events,
            feed=feed,
            timeline=stage_timeline(events, active),
            delivery=next((e["delivery"] for e in events if e.get("delivery")), None),
        )

    def task_logs(self, run: str, execution: typing.Any, offset: int) -> dict[str, typing.Any]:
        """Page through Airflow task files belonging to this recorded stage execution."""
        events = read_events(self.journal, run=run) if run and execution else []
        ref = next(
            (e["airflow"] for e in events if e.get("execution_id") == execution and e.get("airflow")),
            None,
        )
        if not ref or offset < 0:
            raise ValueError("Unknown task execution or log offset")
        root = Path(os.environ["AIRFLOW_HOME"]) / "logs"
        folder = root / ("dag_id=" + ref["dag_id"]) / ("run_id=" + ref["run_id"])
        if folder.resolve() != folder or folder.parent.parent != root:
            raise ValueError("Invalid Airflow run directory")
        parts = []
        remaining = 65536
        for path in sorted(folder.glob("task_id=*/attempt=*.log")):
            if path.resolve() != path or not path.is_file():
                continue
            task = path.parent.name[8:]
            if task == ref["task_id"] and path.name != f"attempt={ref['try_number']}.log":
                continue
            size = path.stat().st_size
            if offset >= size:
                offset -= size
                continue
            with path.open("rb") as handle:
                handle.seek(offset)
                chunk = handle.read(remaining)
            offset = 0
            if not chunk:
                continue
            parts.append(dict(task=task, attempt=path.stem, text=chunk.decode(errors="replace")))
            remaining -= len(chunk)
            if not remaining:
                break
        return dict(parts=parts, bytes=65536 - remaining, more=not remaining)

    def builds(self) -> list[dict[str, typing.Any]]:
        """List controller jobs from the workspace state database."""
        path = self.state / "jobs.sqlite"
        if not path.is_file():
            return []
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute(
                "SELECT id,pipeline,status,attempts,installed,detail FROM jobs ORDER BY rowid DESC LIMIT 12"
            )
            result = []
            for row in rows:
                item = dict(row)
                item["receipts"] = []
                for i in range(row["attempts"] + 1):
                    receipt = self.state / row["id"] / f"receipt-{i}.json"
                    if receipt.is_file():
                        r = json.loads(receipt.read_text())
                        item["receipts"].append(
                            dict(
                                attempt=i,
                                passed=r["passed"],
                                failed=r.get("failed"),
                                checks=r["checks"],
                                missing=r.get("missing_modules", []),
                            )
                        )
                item["detail"] = item["detail"][:500] if item["status"] in {"blocked", "needs_input"} else ""
                result.append(item)
            return result


class Handler(BaseHTTPRequestHandler):
    """Serve local console assets and workspace inspection endpoints."""

    def __init__(self, *args: typing.Any, watermark: Watermark, **kwargs: typing.Any) -> None:
        """Attach the shared workspace reader to this HTTP request."""
        self.watermark = watermark
        super().__init__(*args, **kwargs)

    def send_content(self, content: bytes, mime: str, status: int = 200, etag: str | None = None) -> None:
        """Write the status, MIME type and bytes for one response."""
        self.send_response(status)
        if etag:
            self.send_header("ETag", etag)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(content)

    def send_json(self, value: object, status: int = 200) -> None:
        """Encode a console result as JSON and return its HTTP status."""
        self.send_content(
            json.dumps(value, default=str, allow_nan=False).encode(),
            "application/json",
            status,
        )

    def do_GET(self) -> None:
        """Dispatch local requests to assets or read-only inspection endpoints."""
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
                self.send_json(
                    {
                        "airflow": self.watermark.airflow_url,
                        "database": self.watermark.database.name,
                    }
                )
            elif url.path == "/api/airflow":
                address = self.watermark.airflow_url
                ready = bool(address) and airflow_ready()
                runs = recent(os.environ["AIRFLOW_HOME"]) if ready else []
                self.send_json({"url": address, "ready": ready, "runs": runs})
            elif url.path == "/api/plans":
                self.send_json(self.watermark.plans())
            elif url.path == "/api/tree":
                self.send_json(self.watermark.tree(path))
            elif url.path == "/api/source":
                with self.watermark.source(path).open("rb") as stream:
                    stat = os.fstat(stream.fileno())
                    etag = f'"{stat.st_ino}:{stat.st_size}:{stat.st_mtime_ns}:{stat.st_ctime_ns}"'
                    if self.headers.get("If-None-Match") == etag:
                        self.send_response(HTTPStatus.NOT_MODIFIED)
                        self.send_header("ETag", etag)
                        self.end_headers()
                        return
                    contents = stream.read()
                if path.endswith(".png") and contents.startswith(b"\x89PNG\r\n\x1a\n"):
                    self.send_content(contents, "image/png", etag=etag)
                elif query.get("outline") == ["1"] and path.endswith(".py"):
                    source = contents.decode("utf-8")
                    self.send_content(
                        json.dumps({"text": source, "symbols": source_outline(source)}).encode(),
                        "application/json",
                        etag=etag,
                    )
                else:
                    self.send_content(contents, "text/plain; charset=utf-8", etag=etag)
            elif url.path == "/api/inputs":
                self.send_json(self.watermark.inputs(query.get("source", [""])[0], query.get("table", [""])[0]))
            elif url.path == "/api/database":
                self.send_json(self.watermark.tables(query.get("table", [""])[0], int(query.get("offset", ["0"])[0])))
            elif url.path == "/api/deliveries":
                self.send_json(
                    self.watermark.deliveries(
                        query.get("run", [""])[0],
                        dag_id=query.get("dag_id", [""])[0],
                        dag_run_id=query.get("dag_run_id", [""])[0],
                    )
                )
            elif url.path == "/api/sla":
                from pipelines.common.sla_monitor import status_page

                self.send_json(
                    status_page(
                        self.watermark.source_data,
                        product=query.get("product", [""])[0],
                        state=query.get("state", ["open"])[0],
                        scope=query.get("scope", [""])[0],
                        cursor=query.get("cursor", [""])[0],
                        limit=int(query.get("limit", ["40"])[0]),
                    )
                )
            elif url.path == "/api/task-logs":
                self.send_json(
                    self.watermark.task_logs(
                        query.get("run", [""])[0],
                        query.get("execution", [""])[0],
                        int(query.get("offset", ["0"])[0]),
                    )
                )
            elif url.path == "/api/builds":
                self.send_json(self.watermark.builds())
            elif url.path in {"/", "/repo-explorer.html"}:
                self.send_response(HTTPStatus.TEMPORARY_REDIRECT)
                self.send_header("Location", "/watermark" + ("?" + url.query if url.query else ""))
                self.send_header("Content-Length", "0")
                self.end_headers()
            elif url.path in {
                "/watermark",
                "/assets/markdown-it/markdown-it.umd.min.js",
                "/assets/mermaid/mermaid.min.js",
                "/assets/watermark.js",
                "/assets/work-plan.js",
                "/assets/watermark.css",
            }:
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


def main() -> None:
    """Bind the console server to its configured workspace and address."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--workspace", default=ROOT, type=Path)
    parser.add_argument("--journal", type=Path)
    parser.add_argument(
        "--source",
        action="append",
        type=Path,
        default=[],
        help="Repeat for each local source to inspect",
    )
    parser.add_argument("--bind", choices=["127.0.0.1", "0.0.0.0"], default="127.0.0.1")
    parser.add_argument("--port", type=int, default=58173)
    args = parser.parse_args()
    watermark = Watermark(args.workspace, args.database, args.journal, args.source)
    with ThreadingHTTPServer((args.bind, args.port), partial(Handler, watermark=watermark)) as server:
        print(f"Watermark: http://127.0.0.1:{server.server_port}/watermark", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
