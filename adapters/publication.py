"""Look up a publication by its receipt and marker on a caller-owned read connection."""

import json


def visible_report(con, name):
    """Resolve the newest refined receipt and require its own public marker."""
    row = con.execute(
        """SELECT result FROM watermark_state.stages
        WHERE product=? AND stage='refined' ORDER BY generation DESC LIMIT 1""",
        [name],
    ).fetchone()
    if not row:
        return None
    result = json.loads(row[0])
    marker = con.execute(
        "SELECT row_count FROM main.pipeline_publications WHERE run_id=? AND pipeline_id=?",
        [result["run"], name],
    ).fetchone()
    if result["publication"] != "committed" or marker != (result["row_count"],):
        raise ValueError("Missing or inconsistent report publication marker")
    return result
