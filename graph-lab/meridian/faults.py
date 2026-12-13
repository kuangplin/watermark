"""Small, destructive experiments on disposable DuckDB and RDF copies only."""

from __future__ import annotations

from dataclasses import dataclass

import duckdb
from pyshacl import validate
from rdflib import Graph, Namespace, URIRef

from . import BASE, HERE
from .build import Record
from .graph import EX, materialize, totals
from .reports import stable_id
from .runtime import Store, measure, result


@dataclass(frozen=True)
class Fault:
    """A single perturbation, a measurable invariant and a precise repair."""

    name: str
    hint: str
    layer: str
    change: str
    probe: str
    fix: str


LAYERS = ("Ingestion", "Grain", "Time", "Finance", "Graph", "Attribution")
FAULTS = {
    "join": Fault(
        "Two refunds, one sale",
        "Join every credit straight to the sale.",
        "Grain",
        "CREATE TEMP VIEW bad_sales AS SELECT p.line_id FROM purchases p LEFT JOIN refunds USING(line_id)",
        "SELECT count(*) AS rows, count(distinct line_id) AS lines FROM bad_sales",
        "Aggregate refunds by line before the join. L5 has two credits but only one charge.",
    ),
    "duplicate": Fault(
        "Replayed sale",
        "A file is delivered twice for line L5.",
        "Ingestion",
        "INSERT INTO purchases SELECT * FROM purchases WHERE line_id='L5'",
        "SELECT line_id, count(*) AS copies FROM purchases GROUP BY 1 HAVING count(*)<>1",
        "Deduplicate identical keys at ingestion. Quarantine conflicting versions.",
    ),
    "missing": Fault(
        "Silent missing credit",
        "The second L5 refund disappears.",
        "Finance",
        "DELETE FROM refunds WHERE refund_id='R3'",
        "SELECT line_id, sum(amount) AS credits FROM refunds GROUP BY 1 ORDER BY 1",
        "Recover R3 and rerun the line-level journal comparison. The gap is $15.",
    ),
    "shift": Fault(
        "Same total, wrong week",
        "A $40 refund is linked to L4 instead of L1.",
        "Finance",
        "UPDATE refunds SET line_id='L4' WHERE refund_id='R1'",
        "SELECT line_id, sum(amount) AS credits FROM refunds GROUP BY 1 ORDER BY 1",
        "Recover the original sale reference. Comparing only $665 misses this defect.",
    ),
    "ledger": Fault(
        "Both pipelines agree",
        "Only the independently authored Finance journal moves by $1.",
        "Finance",
        "UPDATE journal SET dollars=dollars+1 WHERE entry_id='01'",
        "SELECT sum(dollars) AS control_total FROM journal",
        "Stop cutover and investigate the signed journal with Finance. A second calculation on the same facts cannot settle this.",
    ),
    "tier": Fault(
        "Overlapping loyalty tiers",
        "An old membership expires one week too late.",
        "Time",
        "UPDATE membership SET valid_to='2026-12-07' WHERE membership_id='M1'",
        """SELECT r.receipt_id, count(*) AS matches FROM receipts r JOIN membership m USING(customer_id)
           WHERE r.sold>=m.valid_from AND r.sold<m.valid_to GROUP BY 1 HAVING count(*)<>1""",
        "Use nonoverlapping, half-open intervals. T3 must match Gold alone.",
    ),
    "cost": Fault(
        "Missing cost history",
        "The new shoe cost starts after a sale.",
        "Time",
        "UPDATE costs SET valid_from='2026-12-02' WHERE cost_id='K2'",
        """SELECT p.line_id FROM purchases p JOIN receipts r USING(receipt_id)
           ANTI JOIN costs c ON p.product_id=c.product_id AND r.sold>=c.valid_from AND r.sold<c.valid_to""",
        "Fill the effective-date gap before computing margin. An inner join silently loses L4.",
    ),
    "fresh": Fault(
        "Week still open",
        "The final fiscal day has no close signal.",
        "Time",
        "UPDATE fiscal_days SET is_closed=0 WHERE day_id='2026-12-06'",
        "SELECT week_id, sum(is_closed) AS complete_days FROM fiscal_days GROUP BY 1 ORDER BY 1",
        "Wait for the close signal. A sale-line total can pass while a whole day is missing.",
    ),
    "stock": Fault(
        "Double-counted stock",
        "A dashboard adds both Sunday balances.",
        "Grain",
        "CREATE TEMP VIEW ending_stock AS SELECT * FROM stock",
        "SELECT sum(on_hand) AS ending_units FROM ending_stock",
        "Use the last complete snapshot. The opening 27 units plus one net unit equals 28.",
    ),
    "transfer": Fault(
        "Unexplained warehouse movement",
        "An inbound transfer is missing.",
        "Finance",
        "DELETE FROM movements WHERE movement_id='U2'",
        "SELECT store_id, product_id, sum(quantity) AS movement FROM movements GROUP BY ALL ORDER BY 1,2",
        "Reconcile opening plus movements to closing by store and product. Restore the five-unit transfer.",
    ),
    "weights": Fault(
        "Stacked offers",
        "Two campaigns take more than 100% of L4.",
        "Attribution",
        "UPDATE allocations SET weight_pct=100 WHERE allocation_id='X4'",
        "SELECT line_id, sum(weight_pct) AS share FROM allocations GROUP BY 1 HAVING sum(weight_pct)<>100",
        "Restore the reviewed 65/35 allocation and require 100% per line.",
    ),
    "campaign": Fault(
        "Event expired",
        "The Winter Edit campaign ends before its purchases.",
        "Attribution",
        "UPDATE events SET ends='2026-11-30' WHERE event_id='E3'",
        """SELECT a.allocation_id FROM allocations a JOIN campaigns c USING(campaign_id) JOIN events e USING(event_id)
           JOIN purchases p ON p.line_id=a.line_id JOIN receipts r ON p.receipt_id=r.receipt_id
           WHERE r.sold NOT BETWEEN e.starts AND e.ends ORDER BY 1""",
        "Verify effective event dates with Marketing and restore the approved campaign window.",
    ),
    "orphan": Fault(
        "Unknown product",
        "A transaction points to P9, which has no catalog entry.",
        "Ingestion",
        "UPDATE purchases SET product_id='P9' WHERE line_id='L5'",
        "SELECT line_id, product_id FROM purchases ANTI JOIN products USING(product_id)",
        "Resolve the foreign key before publishing. Do not silently drop the sale.",
    ),
    "schema": Fault(
        "Column renamed",
        "An upstream system changes gross to ticket_price.",
        "Ingestion",
        "ALTER TABLE purchases RENAME COLUMN gross TO ticket_price",
        "SELECT column_name FROM information_schema.columns WHERE table_name='purchases' ORDER BY ordinal_position",
        "Review the schema change, preserve the contracted column, and verify the new release.",
    ),
    "split": Fault(
        "Split tender",
        "T4 has two payments and two sale lines.",
        "Grain",
        "CREATE TEMP VIEW receipt_payments AS SELECT p.receipt_id, p.paid FROM payments p JOIN purchases USING(receipt_id)",
        "SELECT receipt_id, sum(paid) AS paid FROM receipt_payments GROUP BY 1 ORDER BY 1",
        "Aggregate each side at receipt grain before joining tenders to sales.",
    ),
    "identity": Fault(
        "Two devices, one shopper",
        "One visitor identifier points at a missing person.",
        "Ingestion",
        "UPDATE identities SET customer_id='C9' WHERE visitor_id='V4'",
        "SELECT visitor_id,customer_id FROM identities ANTI JOIN customers USING(customer_id)",
        "Resolve the visitor identity against the customer product before counting distinct shoppers.",
    ),
    "owner": Fault(
        "Missing metric owner",
        "Remove the owner of net sales from the metadata graph.",
        "Graph",
        "Remove wm:owner from ex:metric/net_sales",
        "SHACL MetricShape",
        "Restore the owner triple from the reviewed contract and validate the shape again.",
    ),
    "map": Fault(
        "Wrong R2RML column",
        "A mapping points gross at the discount column.",
        "Graph",
        'rr:column "gross" → rr:column "discount"',
        "SPARQL vs governed event totals",
        "Regenerate the mapping from the product schema. Valid Turtle can still give wrong answers.",
    ),
}
# These three cases deliberately change a reporting view, leaving the physical feed intact.
BASELINES = {
    "join": "CREATE TEMP VIEW bad_sales AS SELECT line_id FROM purchases",
    "stock": "CREATE TEMP VIEW ending_stock AS SELECT * FROM stock WHERE snapshot_day=(SELECT max(snapshot_day) FROM stock)",
    "split": "CREATE TEMP VIEW receipt_payments AS SELECT receipt_id,paid FROM payments",
}


def cases() -> list[Record]:
    """Withhold the correct layer until a learner makes a prediction."""
    return [dict(id=key, name=f.name, hint=f.hint) for key, f in FAULTS.items()]


def graph_observation(store: Store, db: duckdb.DuckDBPyConnection, key: str, broken: bool) -> Record:
    """Check syntactic governance and a semantic mismatch with independent mechanisms."""
    if key == "owner":
        graph = Graph().parse(store.folder / "metadata.ttl", format="turtle")
        if broken:
            graph.remove(
                (URIRef(EX + "metric/net_sales"), Namespace("https://watermark.example/").owner, None)
            )
        ok, _, text = validate(
            graph, shacl_graph=Graph().parse(store.folder / "shapes.ttl", format="turtle")
        )
        return dict(columns=["Conforms"], rows=[[bool(ok)]], detail=str(text))
    text = (store.folder / "mapping.ttl").read_text()
    if broken:
        text = text.replace('rr:column "gross"', 'rr:column "discount"')
    amounts = totals(materialize(db, text)["bindings"])
    return dict(
        columns=["Event", "Allocated sales"],
        rows=[list(item) for item in amounts.items()],
        detail=FAULTS[key].probe,
    )


def observe(store: Store, key: str, broken: bool) -> Record:
    """Rebuild the identical isolated source on every run. No mutation reaches a publication."""
    fault = FAULTS[key]
    with duckdb.connect() as db:
        for file in (BASE, HERE / "legacy.sql", HERE / "finance.sql"):
            db.execute(file.read_text())
        if broken and fault.layer != "Graph":
            db.execute(fault.change)
        elif key in BASELINES:
            db.execute(BASELINES[key])
        for table in store.catalog["products"]:
            db.execute(f'CREATE VIEW "refined_{table}" AS SELECT * FROM "{table}"')
        if fault.layer == "Graph":
            values = graph_observation(store, db, key, broken)
        else:
            values = result(db, fault.probe)
        try:
            dollars = measure(db, store.catalog, "net_sales")["rows"][0][0]
        except duckdb.BinderException:
            if key != "schema":
                raise
            dollars = None
        return dict(
            columns=values["columns"],
            rows=values["rows"],
            detail=values.get("detail", fault.probe),
            net=dollars,
            ledger=db.execute("SELECT sum(dollars) FROM journal").fetchall()[0][0],
        )


def experiment(store: Store, key: str, prediction: str, repair: bool = False, proof: str = "") -> Record:
    """An honest repair requires a prior observation and a fresh matching probe."""
    if key not in FAULTS or prediction not in LAYERS:
        raise ValueError("Select a scenario and predict which control catches it")
    fault = FAULTS[key]
    before = observe(store, key, False)
    after = observe(store, key, True)
    token = stable_id([store.revision, key, prediction, before, after])
    if before == after:
        raise ValueError("This experiment did not expose the failure")
    verified = False
    if repair:
        if proof != token:
            raise ValueError("Run the experiment before restoring the fixture")
        verified = observe(store, key, False) == before
    return dict(
        id=key,
        layer=fault.layer,
        correct=fault.layer == prediction,
        change=fault.change,
        fix=fault.fix,
        before=before,
        after=after,
        repaired=verified,
        proof=token,
    )
