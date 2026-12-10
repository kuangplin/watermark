"""Read a bounded scheduler history for the pinned standalone SQLite deployment."""
from contextlib import closing
from pathlib import Path
import sqlite3


def recent(home):
    db = Path(home) / "airflow.db"
    if not db.is_file():
        return []
    with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as con:
        con.row_factory = sqlite3.Row
        if not con.execute("SELECT 1 FROM sqlite_master WHERE name='dag_run'").fetchone():
            return []
        rows = con.execute("""SELECT d.dag_id,d.run_id,d.state,d.run_type,d.start_date,d.end_date,
            t.task_id,t.state AS task_state,t.try_number FROM dag_run d
            LEFT JOIN task_instance t ON t.dag_id=d.dag_id AND t.run_id=d.run_id AND t.task_id='ingest'
            WHERE d.dag_id='pipeline_delivery' ORDER BY d.id DESC LIMIT 20""")
        return [dict(row) for row in rows]
