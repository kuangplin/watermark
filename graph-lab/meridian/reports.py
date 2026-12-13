"""Trace conflicting reports and reconcile the new model with a separately authored journal."""

from __future__ import annotations

import hashlib
import json
import math
from functools import lru_cache
from typing import Any, cast

import duckdb
import yaml

from . import HERE
from .build import Record
from .runtime import Store, connect, hash_rows, measure, result

TEAMS = ("sales", "merchandising", "marketing", "finance")
WINDOWS = {
    "both": ("2026-11-23", "2026-12-06"),
    "W1": ("2026-11-23", "2026-11-29"),
    "W2": ("2026-11-30", "2026-12-06"),
}


def legacy(store: Store, period: str = "both") -> Record:
    """Each legacy view runs unmodified. The Finance view runs on a separate connection."""
    if period not in WINDOWS:
        raise ValueError("Unknown window")
    reports: Record = {}
    for team in TEAMS:
        view = team + "_dashboard"
        with connect(store.finance if team == "finance" else store.legacy) as db:
            sql = f"SELECT sum(reported) AS net_sales\nFROM {view}\nWHERE sold BETWEEN ? AND ?"
            params = list(WINDOWS[period])
            total = result(db, sql, params, plan=True)
            definition = db.execute(
                "SELECT sql FROM duckdb_views() WHERE view_name=? AND NOT internal", [view]
            ).fetchall()[0][0]
            sample = result(
                db,
                f"SELECT * FROM {view} WHERE sold BETWEEN ? AND ? ORDER BY line_id,reported DESC",
                params,
            )
            reports[team] = dict(
                value=total["rows"][0][0], query=total, definition=definition, sample=sample
            )
    control = reports["finance"]["value"]
    for item in reports.values():
        item["gap"] = item["value"] - control
    return dict(period=period, control=control, reports=reports)


def trace(store: Store, line: str) -> Record:
    """Inspect one line across its two ledgers, pre-aggregation and final result."""
    with connect(store.legacy) as old, connect(store.finance) as finance, store.db() as db:
        original = result(old, "SELECT * FROM purchases WHERE line_id = ?", [line])
        if len(original["rows"]) != 1:
            raise ValueError("Expected exactly one original line")
        return dict(
            original=original,
            refunds=result(old, "SELECT * FROM refunds WHERE line_id = ? ORDER BY posted", [line]),
            joined=result(
                old, "SELECT * FROM marketing_dashboard WHERE line_id = ? ORDER BY refund", [line]
            ),
            entries=result(
                finance,
                "SELECT entry_id, sold, posted, entry_type, dollars FROM journal WHERE line_id=? ORDER BY entry_id",
                [line],
            ),
            governed=measure(db, store.catalog, "net_sales", ("line_id",), {"line_id": line}),
        )


def pipeline(store: Store, name: str) -> Record:
    """Show the real product contract, intermediate rows, stage checks and publication evidence."""
    p = store.catalog["products"].get(name)
    if not p:
        raise ValueError("Unknown product")
    if not store.live:
        return recorded((store.evidence / "products.json").read_text())[name]
    release = store.release(name)
    proof = release["proof"]
    paths = release["files"]
    files = {"contract.yaml": paths[f"contracts/{name}/contract.yaml"]}
    layers: Record = {}
    with connect(store.legacy) as old, store.db() as db:
        layers["source"] = dict(
            data=result(old, f'SELECT * FROM "{name}" ORDER BY "{p["key"]}"'),
            checks=[],
            publication="source",
        )
        sql = "SELECT stage,result FROM watermark_state.stages WHERE product=? AND json_extract_string(result,'$.run')=?"
        evidence = {
            stage: json.loads(text) for stage, text in db.execute(sql, [name, p["run"]]).fetchall()
        }
        for stage in ("raw", "trusted", "refined"):
            files[stage + "/transform.sql"] = paths[f"pipelines/{stage}/{name}/transform.sql"]
            rows = result(db, f'SELECT * FROM "{stage}_{name}" ORDER BY "{p["key"]}"')
            report = evidence.get(stage, {})
            if report.get("release_id") != p["release"]:
                raise ValueError(f"Missing {stage} receipt for {name}")
            lineage = proof["lineage"]["layers"][stage]["columns"]
            parents = [
                [field, info["status"], ", ".join(c["table"] + "." + c["column"] for c in info["value"])]
                for field, info in lineage.items()
            ]
            layers[stage] = dict(
                data=rows,
                checks=report["checks"],
                publication=report["publication"],
                parents=parents,
                committed=report.get("committed_at", ""),
                dag=f"{name}_{stage}",
            )
    return dict(
        name=name,
        product=p,
        files=files,
        layers=layers,
        profile=store.profile["tables"][name],
        tests=proof["checks"],
        fingerprint=proof["lineage"]["fingerprint"],
        proposals=[link for link in store.profile["proposals"] if link["source"] == name],
    )


@lru_cache(maxsize=1)
def recorded(text: str) -> dict[str, Record]:
    """Use the real captured stages when the external Watermark installation is absent."""
    data: dict[str, Record] = json.loads(text)
    return data


def stable_id(payload: Any) -> str:
    """A deterministic evidence digest binds decisions to releases and observations, never timings."""
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def journal(finance: duckdb.DuckDBPyConnection, field: str = "sold") -> list[list[Any]]:
    """Use journal dates and signed dollars, independent of metric SQL and its calendar table."""
    if field not in ("sold", "posted"):
        raise ValueError("Unknown ledger policy")
    sql = f"""SELECT CASE WHEN {field} < '2026-11-30' THEN 'W1' ELSE 'W2' END AS week_id,
                   sum(dollars) AS dollars FROM journal GROUP BY 1 ORDER BY 1"""
    return cast(list[list[Any]], result(finance, sql)["rows"])


@lru_cache(maxsize=1)
def golden_totals(text: str) -> dict[str, float]:
    """Hand-specified full-window controls cover measures outside the Finance journal."""
    return {term.replace(" ", "_"): value for term, value in yaml.safe_load(text)["totals"].items()}


def check_metrics(db: duckdb.DuckDBPyConnection, catalog: Record) -> list[str]:
    """Use one scan per analytical model to check every metric against the fixture."""
    expected = golden_totals((HERE / "golden.yaml").read_text())
    actual: dict[str, Any] = {}
    for name, model in catalog["models"].items():
        expressions = {k: v["expression"] for k, v in catalog["metrics"].items() if v["model"] == name}
        query = f"SELECT {', '.join(expressions.values())} FROM ({model['sql']})"
        actual.update(zip(expressions, db.execute(query).fetchall()[0]))
    return sorted(
        k
        for k in expected.keys() | actual.keys()
        if k not in expected
        or actual.get(k) is None
        or not math.isclose(float(actual[k]), expected[k], rel_tol=1e-10, abs_tol=1e-12)
    )


def checks(db: duckdb.DuckDBPyConnection, finance: duckdb.DuckDBPyConnection, catalog: Record) -> Record:
    """Validate both timing rules, dimensions, stock flows and control totals in one pass."""
    actual = measure(db, catalog, "net_sales", ("week_id", "line_id", "channel", "category"))
    expected = result(
        finance,
        """SELECT CASE WHEN sold<'2026-11-30' THEN 'W1' ELSE 'W2' END AS week_id,
        line_id, channel, category, sum(dollars) AS net_sales
        FROM journal GROUP BY 1,2,3,4 ORDER BY 1,2,3,4""",
    )
    sale = measure(db, catalog, "net_sales", ("week_id",))["rows"]
    post = measure(db, catalog, "posted_sales", ("week_id",))["rows"]
    ledger = journal(finance)
    settled = journal(finance, "posted")
    days = db.execute(
        "SELECT week_id,count(distinct day_id),sum(is_closed) FROM refined_fiscal_days GROUP BY 1 ORDER BY 1"
    ).fetchall()
    bad_shares = db.execute("""SELECT p.line_id FROM refined_purchases p LEFT JOIN refined_allocations a USING(line_id)
        GROUP BY p.line_id HAVING coalesce(sum(a.weight_pct),0)<>100 OR min(a.weight_pct)<=0""").fetchall()
    stock = db.execute("""WITH changes AS (
        SELECT store_id, product_id, sum(quantity) AS qty FROM refined_movements GROUP BY ALL
    ), balances AS (
        SELECT store_id,product_id, sum(CASE WHEN snapshot_day='2026-11-29' THEN -on_hand ELSE on_hand END) AS qty,
               count(distinct snapshot_day) AS days FROM refined_stock GROUP BY ALL
    ) SELECT * FROM balances b FULL JOIN changes m USING(store_id, product_id)
      WHERE b.days IS DISTINCT FROM 2 OR b.qty<>coalesce(m.qty,0)""").fetchall()
    totals = {
        m: measure(db, catalog, m)["rows"][0][0]
        for m in ("gross_sales", "discounts", "refunds", "net_sales", "paid_amount", "attributed_sales")
    }
    failures = check_metrics(db, catalog)
    controls = [
        (
            "Metric contracts",
            "Review " + ", ".join(failures)
            if failures
            else "All 39 whole-window totals match the independent fixture",
            not failures,
        ),
        ("Calendar", "Two complete seven-day fiscal weeks", days == [("W1", 7, 7), ("W2", 7, 7)]),
        (
            "Sale lines",
            "Match Finance by line, week, channel and category",
            actual["rows"] == expected["rows"] and len(actual["rows"]) == 6,
        ),
        ("Sale date", "Each original sale week matches the journal", sale == ledger),
        ("Posting date", "Each settlement week matches the journal", post == settled),
        (
            "Tender",
            "Captured payments tie to charges",
            totals["paid_amount"] == totals["gross_sales"] - totals["discounts"],
        ),
        (
            "Event allocation",
            "Each line sums to 100% and events tie to net sales",
            not bad_shares and totals["attributed_sales"] == totals["net_sales"],
        ),
        ("Stock", "Opening plus movement equals closing by store and product", not stock),
    ]
    return dict(
        controls=[dict(name=n, detail=d, passed=p) for n, d, p in controls],
        totals=totals,
        sale=sale,
        posting=post,
        ledger=ledger,
        settled=settled,
        actual=actual,
        expected=expected,
    )


def reconcile(store: Store) -> Record:
    """A decision requires the same inputs as the checked publication and a passing ledger."""
    with store.db() as db, connect(store.finance) as finance, connect(store.legacy) as source:
        evidence = checks(db, finance, store.catalog)
        snapshot = hash_rows(source, store.catalog["products"], prefix="")
        evidence["controls"].append(
            dict(
                name="Source snapshot",
                detail="Legacy rows still match the publication",
                passed=snapshot == store.pin["rows"],
            )
        )
        journal_hash = stable_id(finance.execute("SELECT * FROM journal ORDER BY entry_id").fetchall())
        # Keep the reviewed report definitions in scope even if all base tables still match.
        views = "SELECT view_name, sql FROM duckdb_views() WHERE NOT internal ORDER BY 1"
        evidence["viewHash"] = stable_id(
            [source.execute(views).fetchall(), finance.execute(views).fetchall()]
        )
    evidence["passed"] = all(c["passed"] for c in evidence["controls"])
    evidence["id"] = stable_id(
        [
            store.revision,
            snapshot,
            journal_hash,
            evidence["viewHash"],
            evidence["controls"],
            evidence["actual"]["rows"],
        ]
    )
    return evidence
