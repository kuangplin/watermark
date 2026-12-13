# Layers and data dictionary

[Project guide](../README.md) · [Execution sequences](sequences.md) · [Tests](testing.md)

## Physical layer

A table's grain tells you what one row represents. That decision determines whether a sum is meaningful. In [seed.sql](../Retail/department/seed.sql) the gross amount already covers the entire line. Multiplying by units again would inflate revenue.

| Published table after the refined_ prefix | RDF class | One row and its key | Links |
|---|---|---|---|
| purchases | SaleLine | One purchase line, line_id | receipt_id, product_id, campaign_id |
| receipts | Transaction | One checkout, receipt_id | customer_id, store_id, sale date |
| customers | Customer | One synthetic shopper, customer_id | tier |
| products | Product | One item, product_id | category |
| stores | Store | One store, store_id | name |
| campaigns | PromotionalEvent | One application of an offer to an event, campaign_id | promo_id, event_id |
| promotions | Promotion | One offer, promo_id | name |
| events | Event | One business event, event_id | inclusive start and end |
| refunds | Refund | One posted credit, refund_id | line_id, posting date, amount |

```mermaid
erDiagram
    CUSTOMER ||--o{ RECEIPT : places
    STORE ||--o{ RECEIPT : records
    RECEIPT ||--|{ SALE_LINE : contains
    PRODUCT ||--o{ SALE_LINE : identifies
    CAMPAIGN ||--o{ SALE_LINE : attributes
    PROMOTION ||--o{ CAMPAIGN : offers
    EVENT ||--o{ CAMPAIGN : hosts
    SALE_LINE ||--o{ REFUND : receives
```

[Watermark bootstrap](../Retail/department/publish.py) exports a deterministic CSV per source table. Raw captures deliveries. Trusted collapses exact repeats and rejects a sentinel ID. Refined preserves that grain for consumers. The CLI builds, verifies, deploys, runs and checks each publication. Deployment selects a release. Publication records a successful run. A change to an input file alone does neither.

The compiler uses this fixture's first-column key convention and matching foreign key names. It checks unique non-null keys and missing references before joining. The model lists entities in join order. This shortcut requires an explicit replacement for composite keys, multiple roles for one entity or general join planning. An attributed line has exactly one campaign in this fixture. A zero discount is valid. Stacked offers and unattributed purchases require a new allocation policy.

## Semantic layer

[model.yaml](../Retail/department/model.yaml) specifies operation, inputs and unit. The compiler recursively expands references. The graph records the same dependencies. Each measure can be grouped by store, department, tier, event, promotion, campaign or week. The total is computed separately. All amounts are whole US dollars before division.

| Measure | Definition | Fixture result |
|---|---|---:|
| Gross sales | Sum gross once per line | $810 |
| Discounts | Sum line discounts | $80 |
| Returns | Sum eligible refund amounts | $65 |
| Net sales | Gross − discounts − returns | $665 |
| Units sold | Sum units before returns | 8 |
| Transactions | Distinct receipts | 4 |
| Shoppers | Distinct customer IDs | 3 |
| Average order value | Net sales / transactions | $166.25 |
| Refund rate | Returns / gross sales | 8.02% |

A shopper can buy in two departments. Adding department shopper counts can count the same person twice. Ratios also need the underlying totals. The SQL uses NULLIF for a zero denominator. The browser displays a dash for an undefined value.

Sales from November 23 through December 6, 2026 are included. Credits posted through December 6 reduce the original line. A later refund can change a historical cohort on a future reviewed refresh. The producer's [cutoff](../Retail/department/cutoffs.json) asserts completeness through a date. A quiet store can have complete data even if its last sale occurred earlier.

## Graph and execution layers

| Term | What it does here | What to inspect |
|---|---|---|
| RDF and Turtle | RDF expresses subject, predicate and object. Turtle writes these statements as text. | Ontology tab |
| OWL and RDFS | Define classes, relationships and their domains and ranges. A domain declaration can imply a type. | SaleLine and hasTransaction |
| PROV-O | Connects an entity class to its refined source. The source carries a Watermark run identifier. | wasDerivedFrom |
| SHACL | Requires an owner, formula, inputs, grain and dimensions for each targeted metric. | [shapes.ttl](../Retail/department/shapes.ttl) |
| RDFLib | Parses metadata and runs a SPARQL path check that each metric reaches a physical field. | [validate_graph](../Retail/department/graph.py) |
| R2RML | Builds a resource identifier from a key and maps literal values and relationships. | MapSaleLine |
| SPARQL | Requests connected resources. OPTIONAL retains sales without refunds. | [query.rq](../Retail/department/query.rq) |
| Ontop and JDBC | Translate the graph request and execute native SQL against the refined tables. | Ontop SQL tab |
| DuckDB and Python | Execute grouped measures and independently recalculate them from graph bindings. | [warehouse_reports and reconcile](../Retail/department/run.py) |

For example, the mapping creates the resource `https://retail.example/SaleLine/L5` and links it to `https://retail.example/Transaction/T4`. The resources share a stable naming scheme even though the physical tables use short IDs. RDFLib holds the metadata. Ontop resolves transactional relationships as requested. Saved traces retain a small copy of query results for learning.

**What the checks prove.** SHACL validates the recorded metadata. The lineage path proves at least one reachable column per metric. The compiler checks relational keys. The verifier compares groups and amounts. None of these establish that the selected accounting policy is the right one for a real retailer. That requires business review.
