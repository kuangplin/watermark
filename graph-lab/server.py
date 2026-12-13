from http.server import SimpleHTTPRequestHandler, HTTPServer
from pathlib import Path
from rdflib import Node
from rdflib.query import ResultRow
from socket import socket
from urllib.parse import urlsplit, parse_qs
import argparse, json, subprocess, sys, sqlite3
import duckdb
from meridian.runtime import Store
from meridian.tools import Request, execute
from Retail.department.contracts import Trace, trace_schema
from Retail.tools import call
from evaluate import benchmark
from lab import model, db, graph, explicit, L, prefix, report, failure, answer

queries = {
    "Metric lineage": "SELECT ?metric ?source ?owner WHERE { ?metric :model/prov:wasDerivedFrom ?source . ?source :owner ?owner }",
    "Order inference": "SELECT ?order ?buyer ?name WHERE { ?order a :Order ; :placedBy ?buyer . ?buyer :name ?name }",
    "Sales components": "SELECT ?part ?formula WHERE { :NetSales :component ?part . ?part :formula ?formula }",
}


def resources() -> dict[str, object]:
    samples = {}
    for name in ["fact_sales", "calendar", "customers"]:
        result = db.execute(f"SELECT * FROM {name} ORDER BY 1 LIMIT 20")
        samples[name] = dict(
            columns=[c[0] for c in result.description or []],
            rows=result.fetchall(),
            count=db.execute(f"SELECT count(*) FROM {name}").fetchall()[0][0],
        )

    def short(t: Node) -> str:
        return t.n3(graph.namespace_manager)

    return dict(
        samples=samples,
        files={
            p: Path(p).read_text()
            for p in [
                "retail.ttl",
                "mapping.ttl",
                "shapes.ttl",
                "metrics.yml",
                "seed.sql",
                "lab.py",
                "evaluate.py",
            ]
        },
        triples=sorted(
            [
                [short(t) for t in triple] + ["Recorded" if triple in explicit else "Inferred"]
                for triple in graph
                if str(triple[0]).startswith(str(L))
                and (
                    triple in explicit
                    or triple
                    in [
                        (L.order5001, L.placedBy, L.customer101),
                        (L.order5001, __import__("rdflib").RDF.type, L.Order),
                    ]
                )
            ]
        ),
        queries={
            name: dict(
                sparql=prefix + q,
                rows=[
                    [short(t) for t in row] for row in graph.query(prefix + q) if isinstance(row, ResultRow)
                ],
            )
            for name, q in queries.items()
        },
        report=report,
        failure=failure,
    )


def department(refresh: bool = False) -> Trace:
    """GET reads the last commit. Only the fixed POST action starts a new job."""
    folder = Path(__file__).resolve().parent / "Retail/department"
    if refresh:
        job = subprocess.run(
            [sys.executable, folder / "run.py"],
            capture_output=True,
            text=True,
            timeout=120,
        )
        if job.returncode:
            reason = job.stderr.strip().splitlines()
            raise ValueError(reason[-1] if reason else "Verification failed")
    return trace_schema.validate_json((folder / "trace.json").read_bytes())


class Handler(SimpleHTTPRequestHandler):
    server: HTTPServer

    def __init__(self, request: socket, client_address: tuple[str, int], server: HTTPServer) -> None:
        super().__init__(request, client_address, server, directory="dist")

    def do_POST(self) -> None:
        # A portable replay can run beside the main checkout on a different loopback port.
        port = self.server.server_port
        if (
            self.path not in ("/api/watermark", "/api/meridian")
            or self.headers.get("Host") not in (f"localhost:{port}", f"127.0.0.1:{port}")
            or self.headers.get("Content-Type") != "application/json"
        ):
            return self.send_error(403)
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= 32000:
                return self.send_error(413)
            body = json.loads(self.rfile.read(length))
            if self.path == "/api/meridian":
                request = Request.model_validate(body)
                return self.respond(execute(Store(), request))
            fields = ("action", "name", "metric", "group", "condition", "draft")
            if not isinstance(body, dict) or any(
                k not in fields or not isinstance(v, str) for k, v in body.items()
            ):
                raise ValueError("Expected named string parameters")
            if body == {"action": "department"}:
                return self.respond(department(refresh=True))
            result = call(**{k: body.get(k, "") for k in fields})
        except (ValueError, OSError, subprocess.TimeoutExpired, duckdb.Error, sqlite3.Error) as exc:
            result = {"error": str(exc)}
        self.respond(result)

    def do_GET(self) -> None:
        url = urlsplit(self.path)
        params = parse_qs(url.query)
        data: object
        if url.path == "/api/run":
            data = answer(params.get("q", [""])[0][:300], params.get("stale") == ["true"])
        elif url.path == "/api/inspect":
            metric = params.get("metric", [""])[0]
            if metric not in model["metrics"]:
                return self.send_error(400)
            query = (
                prefix
                + f"""
SELECT ?owner ?source ?dimension
WHERE {{
  :{metric} :model ?model .
  ?model :owner ?owner ;
    prov:wasDerivedFrom ?source ;
    :dimension ?dimension ;
    :status "certified" .
}}
ORDER BY ?dimension"""
            )
            data = dict(
                query=query,
                rows=[
                    [str(t).replace(str(L), "") for t in row]
                    for row in graph.query(query)
                    if isinstance(row, ResultRow)
                ],
            )
        elif url.path == "/api/department":
            try:
                return self.respond(department())
            except (OSError, ValueError):
                return self.respond({"error": "No valid trace. Run verification to rebuild it."})
        elif url.path == "/api/resources":
            data = resources()
        elif url.path == "/api/tests":
            data = benchmark()
        else:
            return super().do_GET()
        self.respond(data)

    def respond(self, data: object) -> None:
        body = json.dumps(data, default=str).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Serve the local Graph Lab workspaces.")
    parser.add_argument("--port", type=int, default=8765)
    with HTTPServer(("127.0.0.1", parser.parse_args().port), Handler) as server:
        print(f"Graph Lab is ready at http://127.0.0.1:{server.server_port}/#meridian", flush=True)
        server.serve_forever()
