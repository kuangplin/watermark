"""Resolve a small business vocabulary through RDF and call bounded, deterministic tools."""

from __future__ import annotations

import re
import time
from dataclasses import asdict, dataclass
from functools import lru_cache

from rdflib.query import ResultRow

from .build import Record
from .graph import EX, compare, lineage, parse
from .reports import reconcile, stable_id
from .runtime import Store, connect, measure, result

EVENT_QUESTION = (
    "Which promotional events generated the highest net sales among loyalty customers last week?"
)
WHY = "Why did online net sales decline last week?"
EXAMPLES = [
    EVENT_QUESTION,
    WHY,
    "Net sales by week",
    "Who owns the datasets supporting net sales?",
    "Conversion rate by device",
    "Stock on hand by category",
    "Revenue recently",
    "Profit by individual customer",
]
DIMS = {
    "category": "category",
    "department": "department_name",
    "week": "week_id",
    "fiscal week": "week_id",
    "channel": "channel",
    "tier": "tier_at_sale",
    "region": "region_name",
    "store": "store_name",
    "event": "event_name",
    "promotion": "promo_name",
    "audience": "audience",
    "brand": "brand_name",
    "segment": "segment_name",
    "device": "device",
    "tender": "tender",
    "return channel": "return_channel",
}
TERMS = {
    "last week": ("week_id", "W2"),
    "previous week": ("week_id", "W1"),
    "online": ("channel", "Online"),
    "in store": ("channel", "Store"),
    "guests": ("audience", "Guest"),
    "loyalty customers": ("audience", "Member"),
    "members": ("audience", "Member"),
    "beauty": ("category", "Beauty"),
    "shoes": ("category", "Shoes"),
    "home": ("category", "Home"),
}
VOCAB = """PREFIX wm: <https://watermark.example/>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
SELECT ?metric ?term WHERE {
  ?metric a wm:Metric ; (rdfs:label|wm:alias) ?term .
} ORDER BY ?metric ?term"""


@dataclass(frozen=True)
class Intent:
    """The only inputs a planner can send to the measurement tool."""

    metric: str
    groups: tuple[str, ...]
    filters: dict[str, str]
    operation: str = "measure"


@lru_cache(maxsize=4)
def vocabulary(text: str) -> dict[str, str]:
    """Resolve declared names and aliases, retaining ambiguities rather than choosing by order."""
    phrases: dict[str, str] = {}
    for row in parse(text).query(VOCAB):
        if isinstance(row, ResultRow):
            name = str(row[0]).split("/")[-1]
            term = str(row[1]).lower()
            if term in phrases and phrases[term] != name:
                raise ValueError("Ambiguous vocabulary in graph")
            phrases[term] = name
    return phrases


def intent(store: Store, question: str) -> Intent:
    """Match complete phrases and reject leftovers so an unknown qualifier cannot disappear."""
    text = " ".join(re.sub(r"[^a-z0-9 ]", " ", question.lower()).split())
    if re.search(
        r"\b(email|phone number|address|individual customer|customer id|names|password)\b", text
    ):
        raise ValueError("Restricted customer information. Ask for an aggregate instead.")
    if any(word in text.split() for word in ("recent", "recently", "lately")) or text in (
        "sales",
        "revenue",
        "sales last week",
        "revenue last week",
    ):
        raise ValueError("Ambiguous request. Choose gross sales or net sales and a fiscal week.")
    if "this week" in text:
        raise ValueError("The current week is incomplete. Use last week.")
    # Normalize qualifiers before looking up metric names. "Customers" is itself a metric.
    text = text.replace("loyalty customers", "members")
    event = "promotional events" in text or "by event" in text or "by promotion" in text
    operation = "drivers" if text.startswith("why ") else "lineage" if "who owns" in text else "measure"
    words = vocabulary((store.folder / "metadata.ttl").read_text())
    term = next(
        (
            key
            for key in sorted(words, key=len, reverse=True)
            if re.search(r"\b" + re.escape(key) + r"\b", text)
        ),
        None,
    )
    if not term:
        raise ValueError("No supported metric. Try a question from the examples.")
    metric = words[term]
    text = re.sub(r"\b" + re.escape(term) + r"\b", " ", text, count=1)
    groups: tuple[str, ...] = ()
    if event and metric in ("net_sales", "attributed_sales"):
        metric = "attributed_sales"
    if "promotional events" in text:
        groups = ("event_name",)
        text = text.replace("promotional events", " ")
    if "highest" in text:
        if metric != "attributed_sales" or not groups:
            raise ValueError("Ranking is supported for promotional events only.")
        operation = "rank"
    for label, dim in sorted(DIMS.items(), key=lambda kv: -len(kv[0])):
        pattern = r"\bby " + label + r"\b"
        if re.search(pattern, text):
            if dim not in groups:
                groups = (*groups, dim)
            text = re.sub(pattern, " ", text)
            break
    filters: dict[str, str] = {}
    for key, (dim, value) in TERMS.items():
        if re.search(r"\b" + key + r"\b", text):
            if dim in filters:
                raise ValueError("Ambiguous filters. Choose one value per dimension.")
            filters[dim] = value
            text = re.sub(r"\b" + key + r"\b", " ", text)
    filler = "what was were is the are show me total for in among did how much many please during".split()
    if operation == "lineage":
        filler += ["who", "owns", "datasets", "supporting"]
        if filters or groups:
            raise ValueError("Ask who owns a metric without a breakdown.")
    if operation == "rank":
        if groups != ("event_name",):
            raise ValueError("Rank events on their own. Select one channel as a filter.")
        filler += ["which", "generated", "highest"]
    if operation == "drivers":
        filler += ["why", "decline", "change", "drop"]
        if metric != "net_sales" or filters.get("week_id") != "W2" or groups:
            raise ValueError("The driver exercise compares net sales last week with the week before.")
        del filters["week_id"]
        groups = ("week_id",)
    leftover = set(text.split()) - set(filler)
    if leftover:
        raise ValueError("Unsupported qualifier. Try a listed measure, week or dimension.")
    model = store.catalog["models"][store.catalog["metrics"][metric]["model"]]
    if not {*groups, *filters} <= set(model["dimensions"]):
        raise ValueError("The contract excludes that breakdown or period.")
    return Intent(metric, groups, filters, operation)


def ask(store: Store, question: str) -> Record:
    """Return observable evidence, with a qualified result when a control is missing."""
    try:
        plan = intent(store, question)
    except ValueError as exc:
        msg = str(exc)
        status = "Ambiguous" if msg.startswith("Ambiguous") else "Unsupported"
        return dict(
            status=status,
            message=msg,
            question=question,
            steps=[dict(tool="resolve_concept", detail=msg)],
        )
    metric = store.catalog["metrics"][plan.metric]
    upstream = lineage(store, plan.metric)
    evidence = reconcile(store)
    steps = [
        dict(tool="resolve_concept", detail=f"{EX}metric/{plan.metric}", code=VOCAB),
        dict(tool="get_metric_definition", detail=metric["description"], code=metric["expression"]),
        dict(
            tool="get_valid_dimensions",
            detail=", ".join(store.catalog["models"][metric["model"]]["dimensions"]),
        ),
        dict(
            tool="get_lineage",
            detail=f"{len(upstream['rows'])} upstream products",
            code=upstream["sparql"],
        ),
    ]
    drivers = []
    if plan.operation == "lineage":
        answer = upstream
        message = "Upstream teams include " + ", ".join(sorted({r[1] for r in upstream["rows"]})) + "."
    else:
        with store.db() as db:
            answer = measure(db, store.catalog, plan.metric, plan.groups, plan.filters)
            steps.append(
                dict(
                    tool="query_metric",
                    detail=f"{len(answer['rows'])} groups in DuckDB",
                    code=answer["sql"],
                )
            )
            message = metric["description"] + "."
            if plan.operation == "drivers" and [row[0] for row in answer["rows"]] != ["W1", "W2"]:
                return dict(
                    status="Unsupported",
                    question=question,
                    message="This comparison needs observations in both fiscal weeks. Broaden the filters.",
                    steps=steps,
                )
            if not answer["rows"] or answer["rows"][0][-1] is None:
                return dict(
                    status="Unsupported",
                    question=question,
                    message="No observations matched that selection.",
                    steps=steps,
                )
            if plan.operation == "drivers":
                for key, sign in (("gross_sales", 1), ("discounts", -1), ("refunds", -1)):
                    split = measure(db, store.catalog, key, plan.groups, plan.filters)
                    prior, current = split["rows"]
                    drivers.append(
                        dict(
                            metric=key,
                            previous=prior[1],
                            current=current[1],
                            effect=sign * (current[1] - prior[1]),
                        )
                    )
                before, after = [row[1] for row in answer["rows"]]
                if sum(x["effect"] for x in drivers) != after - before:
                    raise ValueError("Arithmetic effects failed to reconcile")
                message = f"Net sales moved from ${before:,.2f} to ${after:,.2f}. The components explain the arithmetic. No causal evidence is available."
            if plan.operation == "rank":
                answer["rows"].sort(key=lambda row: -row[-1])
                winner = answer["rows"][0]
                message = f"{winner[0]} led with ${winner[1]:,.2f} in allocated net sales. The allocation does not establish incremental lift."
    verified = evidence["passed"]
    if plan.operation == "rank" and plan.filters == {"audience": "Member", "week_id": "W2"}:
        graph = compare(store)
        verified = verified and graph["events"] == dict(answer["rows"])
        steps.append(
            dict(tool="verify_graph", detail=f"Matched RDFLib and Ontop query {graph['virtual']['id']}")
        )
    steps.append(
        dict(
            tool="validate_result",
            detail=f"{sum(c['passed'] for c in evidence['controls'])} of {len(evidence['controls'])} controls passed",
        )
    )
    return dict(
        question=question,
        status="Verified" if verified else "Qualified",
        intent=asdict(plan),
        steps=steps,
        message=message if verified else "A control failed. Hold this result for review.",
        answer=answer if verified else None,
        drivers=drivers if verified else [],
        evidence=dict(
            id=evidence["id"],
            revision=store.revision,
            asOf="2026-12-06",
            scope="The journal checks sales by line. All 39 full-period totals are checked against fixture answers.",
            queryId=stable_id([plan.metric, plan.groups, plan.filters, answer["rows"], store.revision]),
            checks=evidence["controls"],
            lineage=upstream,
            mode=store.mode,
        ),
    )


# This plausible legacy report takes full credit per offer. The mistake survives a correct refund join.
DIRECT = """WITH credits AS (SELECT line_id, sum(amount) AS refunded FROM refunds GROUP BY line_id)
SELECT e.event_name, sum(p.gross-p.discount-coalesce(x.refunded,0)) AS attributed_sales
FROM purchases p
JOIN receipts r USING(receipt_id)
JOIN membership m ON m.customer_id = r.customer_id AND r.sold >= m.valid_from AND r.sold < m.valid_to
LEFT JOIN credits x ON x.line_id = p.line_id
JOIN allocations a ON a.line_id = p.line_id
JOIN campaigns c ON c.campaign_id = a.campaign_id
JOIN events e ON c.event_id = e.event_id
WHERE r.sold BETWEEN '2026-11-30' AND '2026-12-06' AND m.tier_at_sale <> 'Guest'
GROUP BY e.event_name ORDER BY e.event_name"""
MART = """SELECT e.event_name, sum((s.gross-s.discount-s.credit)*a.weight_pct*0.01) AS attributed_sales
FROM sale_line_mart s
JOIN refined_allocations a ON a.line_id = s.line_id
JOIN refined_campaigns c ON c.campaign_id = a.campaign_id
JOIN refined_events e ON c.event_id = e.event_id
WHERE s.week_id = 'W2' AND s.audience = 'Member'
GROUP BY e.event_name ORDER BY e.event_name"""


def paths(store: Store) -> Record:
    """Run four paths against the same question. Keep cold Java startup separate from SQL time."""
    with connect(store.legacy) as old, store.db() as db, connect(store.finance) as finance:
        direct = result(old, DIRECT)
        fixed = result(
            old,
            DIRECT.replace(
                "sum(p.gross-p.discount-coalesce(x.refunded,0))",
                "sum((p.gross-p.discount-coalesce(x.refunded,0))*a.weight_pct*0.01)",
            ),
        )
        setup = "CREATE TEMP TABLE sale_line_mart AS " + store.catalog["models"]["sales"]["sql"]
        start = time.perf_counter()
        db.execute(setup)
        build_ms = round((time.perf_counter() - start) * 1000, 3)
        dimensional = result(db, MART)
        semantic = measure(
            db,
            store.catalog,
            "attributed_sales",
            ("event_name",),
            {"week_id": "W2", "audience": "Member"},
        )
        # L4 is the only member sale that week. The journal supplies an independent total.
        control = finance.execute("SELECT sum(dollars) FROM journal WHERE line_id='L4'").fetchall()[0][0]
    start = time.perf_counter()
    agent = ask(store, EVENT_QUESTION)
    if agent["status"] != "Verified":
        raise ValueError("The agent could not verify this run")
    verified = dict(
        agent["answer"],
        ms=round((time.perf_counter() - start) * 1000, 3),
        sql=agent["steps"][3]["code"] + "\n\n" + agent["answer"]["sql"],
    )
    runs = []
    for name, item in zip(
        ("Legacy SQL", "Dimensional mart", "Semantic layer", "Graph + agent"),
        (direct, dimensional, semantic, verified),
    ):
        amount = sum(row[1] for row in item["rows"])
        runs.append(
            dict(
                name=name,
                **item,
                value=amount,
                passed=amount == control and dict(item["rows"]) == dict(fixed["rows"]),
            )
        )
    return dict(
        question=EVENT_QUESTION,
        control=control,
        runs=runs,
        fixed=fixed,
        buildMs=build_ms,
        setup=setup,
        steps=agent["steps"],
    )
