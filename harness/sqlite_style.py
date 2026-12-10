"""Format source schemas with the SQLite dialect, including STRICT tables and triggers."""

from __future__ import annotations

import os
import subprocess
import typing
from pathlib import Path


def is_sqlite_source(path: Path | str) -> bool:
    """Identify source.sql and explicitly named *.sqlite.sql scripts in any directory."""
    name = Path(path).name.lower()
    return name == "source.sql" or name.endswith(".sqlite.sql")


def format_sqlite(sql: str, *, tool_root: Path | None = None) -> str:
    """Return canonical SQLite text using the installed checkout's pinned formatter."""
    default = str(Path(__file__).resolve().parents[1])
    checkout = Path(tool_root or os.environ.get("WATERMARK_FORMAT_TOOLS", default))
    cli = checkout / "node_modules/sql-formatter/bin/sql-formatter-cli.cjs"
    if not cli.is_file():
        raise RuntimeError("Install the SQLite formatter with npm ci --ignore-scripts in the checkout.")
    result = subprocess.run(
        ["node", str(cli), "--language", "sqlite", "--config", '{"keywordCase":"upper","tabWidth":4}'],
        input=sql,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
    )
    if result.returncode:
        raise ValueError(result.stderr.strip() or "SQLite formatter failed.")
    return result.stdout


def sqlite_format_issues(path: Path | str, sql: str, *, tool_root: Path | None = None) -> list[dict[str, typing.Any]]:
    """Locate the first formatting difference or report a formatter parsing failure."""
    try:
        formatted = format_sqlite(sql, tool_root=tool_root)
    except ValueError as exc:
        return [
            dict(tool="sql-formatter", code="SQLITE_FORMAT_PARSE", path=str(path), line=1, column=1, message=str(exc))
        ]
    if sql == formatted:
        return []
    line = 1
    for original, canonical in zip(sql.splitlines(keepends=True), formatted.splitlines(keepends=True)):
        if original != canonical:
            break
        line += 1
    return [
        dict(
            tool="sql-formatter",
            code="FORMAT",
            path=str(path),
            line=line,
            column=1,
            message="Run scripts/format-code --write.",
        )
    ]
