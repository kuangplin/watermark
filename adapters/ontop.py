"""Run a fixed read query with an operator-installed Ontop CLI."""

import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

BASE = "https://watermark.example/"


def ontop(database: Path, name: str, spec: dict, mapping_text: str) -> str:
    """Use an installed Ontop CLI for a bounded virtual graph demonstration."""
    with TemporaryDirectory() as folder:
        root = Path(folder)
        (root / "map.ttl").write_text(mapping_text)
        (root / "db.properties").write_text(
            f"jdbc.url=jdbc:duckdb:{database}\njdbc.driver=org.duckdb.DuckDBDriver\njdbc.property.duckdb.read_only=true\n"
        )
        terms = " ; ".join(f"<{BASE}{name}/{d}> ?v{i}" for i, d in enumerate(spec["dimensions"] + [spec["column"]]))
        (root / "read.rq").write_text("SELECT * WHERE { ?row " + terms + " } ORDER BY ?row LIMIT 100")
        try:
            result = subprocess.run(
                [
                    os.environ.get("ONTOP_CLI", "ontop"),
                    "query",
                    "-m",
                    str(root / "map.ttl"),
                    "-p",
                    str(root / "db.properties"),
                    "-q",
                    str(root / "read.rq"),
                    "-o",
                    str(root / "rows.csv"),
                ],
                capture_output=True,
                text=True,
                timeout=60,
            )
        except subprocess.TimeoutExpired as exc:
            raise ValueError("Ontop timed out") from exc
        # Some CLI versions exit zero even after a JDBC error. Require a CSV header.
        rows = root / "rows.csv"
        if result.returncode or not rows.is_file() or not rows.stat().st_size:
            raise ValueError("Ontop failed: " + (result.stdout + result.stderr)[-1500:])
        return rows.read_text()
