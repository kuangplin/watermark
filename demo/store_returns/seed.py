"""Create the demo store database, preserving all subsequent operator edits."""

import sqlite3
from contextlib import closing
from pathlib import Path


def seed(source: Path) -> None:
    """Populate the sample returns database used by the scheduled demo."""
    source = Path(source)
    source.parent.mkdir(parents=True, exist_ok=True)
    schema = Path(__file__).with_name("source.sql").read_text()
    with closing(sqlite3.connect(source, timeout=30)) as db, db:
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("BEGIN IMMEDIATE")
        # This producer-owned view is independent of the outbox and warehouse SQL.
        # Install it for existing sources too, without replacing any operator data.
        db.execute("""CREATE VIEW IF NOT EXISTS return_totals AS
            SELECT store, product, sum(quantity) AS total_units
            FROM return_lines GROUP BY store, product""")
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='return_feed_state'").fetchone():
            return
        # executescript commits any active transaction first. Execute complete
        # statements individually to hold the same writer lock through seeding.
        statement = ""
        for line in schema.splitlines(keepends=True):
            statement += line
            if sqlite3.complete_statement(statement):
                db.execute(statement)
                statement = ""
        for store, return_id in [("Downtown", 101), ("Downtown", 102), ("Uptown", 101)]:
            db.execute("INSERT INTO return_headers VALUES (?, ?)", (store, return_id))
        db.executemany(
            "INSERT INTO return_lines VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                ("Downtown", 101, 1, "kettle", 1, 1, 1796893200000000),
                ("Downtown", 101, 2, "toaster", 1, 1, 1796893200000000),
                ("Downtown", 102, 1, "kettle", 1, 1, 1796893200000000),
                ("Uptown", 101, 1, "kettle", 1, 1, 1796893200000000),
            ],
        )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    seed(parser.parse_args().database)
