# Meridian from one receipt to a reviewed answer

[Start the lab](../README.md#start-with-meridian) · [Run the commands](../meridian/README.md) · [Field guide](meridian-course.md) · [Migrate a team](migration.md)

Read the system in two directions. An engineer starts with a row and publishes its meaning. An analyst starts with a question and follows the evidence back to that row. The two paths meet at the same versioned definition.

## What each layer owns

| Layer | Question it answers | Inspect it |
|---|---|---|
| Source | What was recorded, and what did the old reports do? | [Receipt fixture](../Retail/department/seed.sql), [legacy warehouse and views](../meridian/legacy.sql), [Finance control](../meridian/finance.sql) |
| Physical product | Which team stands behind these records, at what grain, from which delivery? | [Owner, entity, key and links](../meridian/model/products.yaml), [recorded contracts and stage results](../meridian/sample/products.json) |
| Analytical model | Which joins preserve the intended population? | [Sales SQL](../meridian/model/sales.sql), [all models](../meridian/model/) |
| Semantic layer | How is the measure calculated and where may it be grouped? | [Metric definitions](../meridian/model/bundle.yaml), [compiled catalog](../meridian/sample/catalog.json) |
| Ontology and metadata graph | What do terms mean and which owners, columns and runs support them? | [RDF vocabulary and facts](../meridian/sample/metadata.ttl), [constraints](../meridian/sample/shapes.ttl) |
| Row mapping | How does a relational row appear as a graph resource? | [R2RML](../meridian/sample/mapping.ttl), [graph query](../meridian/retail.rq), [captured SQL](../meridian/sample/ontop.json) |
| Planner and execution | Which bounded tools answer this particular question? | [Planner](../meridian/agent.py), [request types and dispatcher](../meridian/tools.py), [DuckDB runner](../meridian/runtime.py) |
| Verification and migration | What evidence justifies the answer or a change of route? | [Checks](../meridian/reports.py), [independent expectations](../meridian/golden.yaml), [decision rules](../meridian/desk.py) |

A physical product such as `refunds` publishes records. A semantic data product publishes an interpretation that others can reuse. In this lab the latter includes a catalog revision, model SQL, metric contracts, owner and source identities, allowed breakdowns, graph metadata, mapping and controls. A reporting consumer can ask for one named metric without adopting every other convention in the warehouse.

## 1. From an existing table to a release

`python -m meridian build` starts in [the CLI](../meridian/__main__.py). [The builder](../meridian/build.py) creates two DuckDB files on first use. It talks to Watermark through its public executable. The lab does not insert rows into the published warehouse or manufacture receipts.

```mermaid
sequenceDiagram
    participant L as Lab builder
    participant S as Legacy DuckDB
    participant W as Watermark CLI
    participant D as Published DuckDB
    participant F as Finance journal
    L->>W: Profile the existing database
    W->>S: Inspect base tables and parse view definitions
    W-->>L: Counts, key candidates and proposed links
    loop Each reviewed product
        L->>W: Adopt a new table or inspect status
        alt New or unused scaffold
            W->>S: Read a bounded snapshot in key order
            L->>W: Build and verify the author revision
            L->>W: Run the verified delivery
            W->>D: Commit raw, trusted and refined stages
        else Already published
            W-->>L: Require unchanged release and confirmed report
        end
        L->>W: Verify the local report
        W-->>L: Release ID, run ID and row count
    end
    L->>W: Compile the reviewed bundle
    W->>D: Validate keys, relationships, SQL and output grains
    W-->>L: Candidate catalog, graph, mapping and shapes
    L->>D: Compare with the ordered source records
    L->>F: Reconcile sale lines and both time rules
    L->>L: Check all totals and fresh graph parity
    L->>L: Replace the selected revision on success
```

**Discovery suggests.** The profiler reads counts and declared SQL. It does not run unknown legacy views. A unique observed column is a candidate key. A repeated field name is a candidate join. The reviewed declarations explicitly choose a key and link direction. A consumer should be able to identify who reviewed that choice.

**Watermark captures.** The snapshot adapter opens one local table read-only, rejects incompatible schema and nulls, and serializes rows into the existing bounded release format. The derived identity pipelines keep the rows intact. Raw captures the delivery, trusted evaluates the contract and refined publishes consumer-facing rows. Each stage has its own DAG, transformation and checks. Inspect actual SQL in [Pipelines](http://127.0.0.1:8765/#meridian/pipelines).

**Publication is an additional decision.** A raw transaction can commit while the report still says `pending`. A consumer needs the selected release, a matching independent verifier receipt, the expected refined run and a committed publication marker. A missing marker or unreadable report cannot authorize an automatic second delivery. The reader checks those bindings and compares the small tables in key order. A matching row count alone would miss an edited amount.

**The bundle is a separate boundary.** The framework compiles a candidate into a revision directory. The lab compares its contents with the sources, independently checks the Finance entries and fixture totals, and compares Ontop with RDFLib before selecting it. The selector is replaced atomically. The 28 separate physical releases are not one distributed transaction. If a constituent release moves, the old selection can become unreadable. The lab withholds it until reviewed.

## 2. Data dictionary and join rules

The 28 physical products contain 121 records. All monetary inputs use synthetic whole USD. Percentage weights allocate fractional dollars. Dates are ISO strings for this restricted snapshot adapter. The [product declarations](../meridian/model/products.yaml) give the exact keys, entity names, owners and child-to-parent links.

| Area | Products | What one record means |
|---|---|---|
| Checkout | `receipts`, `purchases`, `fulfillment`, `payments` | One transaction, one sale line, its receipt’s channel and one tender respectively. T4 has two lines and two payments. |
| Customer | `customers`, `membership`, `identities`, `segments` | Customer, dated tier, visitor-to-customer link and customer segment. C1 has two visitor IDs. |
| Merchandise | `products`, `departments`, `brands`, `assortment`, `costs` | Product, department, brand, dated assignment and dated unit cost. |
| Geography | `stores`, `regions`, `territories` | Store, region and dated store assignment. |
| Promotions | `events`, `promotions`, `campaigns`, `allocations`, `budgets` | Occasion, offer, offer at an event, share of a sale line, event budget. |
| Time and credits | `fiscal_days`, `refunds`, `return_desks` | Closed fiscal day, posted credit and where each credit was processed. |
| Digital | `visits`, `carts` | One session and one cart observation. Preserve sessions without a cart. |
| Stock | `stock`, `movements` | Product balance at one store and close, or one signed change. |

A direct link from a child to its parent must resolve. Historical joins add a second condition, `valid_from ≤ sold < valid_to`. A sale on Nov 30 belongs to the new membership interval. The model compiler compares the **multiset** of output keys to the declared anchor using `EXCEPT ALL` in both directions. A dropped key and a duplicated key can cancel in a row count. They cannot cancel in this comparison.

| Model and grain | Metrics | Guard against |
|---|---:|---|
| [sales](../meridian/model/sales.sql) · sale line | 16 | Refund fanout, current attributes rewriting history, adding distinct order counts |
| [attribution](../meridian/model/attribution.sql) · allocation | 3 | Every promotion taking full credit for the same sale |
| [spend](../meridian/model/spend.sql) · event | 3 | Repeating the event budget per sale |
| [returns](../meridian/model/returns.sql) · refund | 3 | Confusing the original channel with the return desk |
| [posting](../meridian/model/posting.sql) · day | 3 | Dropping credits on days without purchases |
| [web](../meridian/model/web.sql) · visit | 6 | Counting only visits with carts or treating visitor IDs as people |
| [balance](../meridian/model/balance.sql) · latest stock record | 2 | Summing multiple closing snapshots |
| [flow](../meridian/model/flow.sql) · movement | 1 | Losing the sign of a stock adjustment |
| [tenders](../meridian/model/tenders.sql) · payment | 2 | Joining every payment to every line |

The 39 metrics use sums, distinct counts, differences and ratios. The compiler also supports addition. A ratio divides the selected totals with `NULLIF(denominator, 0)`. Average order value is $665 / 4 = $166.25. There are two orders in each of three categories, yet only four distinct orders overall. Recompute distinct counts and ratios at the requested grain.

### A receipt you can audit

T4 belongs to customer C3, a guest at Union Square. L5 contains two beauty units with a $160 gross and a $20 discount. R2 and R3 credit $10 and $15. The legacy join returns two rows of $130 and $125, or $255. The governed model aggregates both credits first and returns $160 − $20 − $25 = $115. The simplified SQL below isolates the correction. Use the generated SQL tab for the complete model.

```sql
WITH credits AS (
    SELECT line_id, SUM(amount) AS credit FROM refined_refunds GROUP BY line_id
)
SELECT p.line_id, p.gross - p.discount - COALESCE(c.credit, 0) AS net_sales
FROM refined_purchases p LEFT JOIN credits c USING (line_id)
WHERE p.line_id = 'L5'
```

The two weeks are Monday through Sunday, Nov 23–29 and Nov 30–Dec 6. R1 is the $40 credit on L1 posted Dec 2. Sale-date reporting puts it in week one. Posting-date reporting puts it in week two. The two totals agree at $665 while each week moves by $40. The desk labels these reporting policies v1 and v2. Both are independently defined metrics in the same compiled bundle.

## 3. What the graph adds

RDF represents a statement as subject, predicate and object. A resource has a stable identifier called an IRI. Turtle is the text format used here. A triple store is the program retaining these statements. RDFLib holds the small graphs in memory. DuckDB holds the authoritative rows in the live exercise.

```turtle
@prefix wm: <https://watermark.example/> .
@prefix prov: <http://www.w3.org/ns/prov#> .

<https://watermark.example/meridian/metric/net_sales>
    a wm:Metric ;
    wm:owner "finance" ;
    prov:wasDerivedFrom <https://watermark.example/meridian/model/sales> .
```

- **RDFS** classifies entities and relates properties to classes. A refund-to-line link has a Refund domain and SaleLine range. These statements support inference. Database tests still check actual keys.
- **OWL** declares inverse links and a transitive dependency. The compiler runs OWL RL on the dependency edges and retains their closure. If a metric depends on a model that depends on a product, a SPARQL query can find the product directly.
- **PROV-O** keeps immediate derivations in `prov:wasDerivedFrom` and records the generating run in `prov:wasGeneratedBy`. The lineage query returns product, owner and run. For net sales it finds the 15 products used by the sales model. This is model-level dependency, so some fields serve other metrics on the same model.
- **SHACL** checks the described metadata. A metric needs one owner, one expression, one valid model and a dependency. A product needs a key, owner and release. Removing an owner fails validation. SHACL does not prove that a calculated dollar is correct.
- **R2RML** defines how a relational row yields graph statements. A triples map names the logical table, creates a subject from the key and supplies predicates whose objects are values or other resources.

**Try the reverse question.** Select Net sales → Impact → Refunds in the knowledge graph, or run `.venv/bin/python -m meridian impact refunds`. The query fixes the product and asks which metrics depend on it. The result lists 28 metrics across Finance, Loyalty, Marketing, Operations and Sales. Follow a metric back to its sources. This is a review list at model grain. A change to a descriptive column may leave every result identical. The customers identity table has zero model reads because these models use receipt IDs and dated memberships directly. Physical foreign keys still depend on that table. Check both kinds of relationship before removing a source.

Trace `?amount` in [the query](../meridian/retail.rq). In [the mapping](../meridian/sample/mapping.ttl), `ex:map_refunds` reads `refined_refunds`. The subject template yields `https://watermark.example/meridian/Refund/R2`. The `ex:refunds_amount` predicate uses the column `amount`, giving 10. The `ex:refunds_to_line_id` template points at `https://watermark.example/meridian/SaleLine/L5`. Both maps must construct exactly the same sale-line identifier.

```mermaid
sequenceDiagram
    participant Q as Fixed SPARQL
    participant O as Ontop
    participant D as DuckDB
    participant R as RDFLib
    participant V as Verifier
    Q->>O: Pattern, ontology and R2RML
    O->>D: Reformulated SQL through read-only JDBC
    D-->>O: Native rows
    O-->>V: Query ID, SQL and bindings
    D-->>R: Refined records
    R->>R: Apply the supported mapping templates
    Q->>R: Same pattern over materialized facts
    R-->>V: Second set of bindings
    V->>V: Compare rows with multiplicities
    V->>D: Run governed allocation SQL
    D-->>V: Event totals
    V->>V: Reconcile by identity and weight
```

**Three distinct uses of graph technology.** The metadata graph has 2,255 triples describing definitions and lineage. The reference graph materializes 739 fact triples in memory using the emitted subset of R2RML. Ontop instead translates the row pattern into native SQL at query time. The virtual route does not need the reference copy. The lab builds one for comparison. A transitive-property declaration used by the earlier OWL RL step is excluded from the ontology passed to Ontop. This fixed query exercises a bounded read, optional credits and temporal filters. It is not a general SPARQL endpoint.

Ten bindings describe six lines. Four lines have one binding each. L4 has two promotions and no credit. L5 has two promotions and two credits, producing four combinations. The verifier identifies each sale, allocation and refund separately. For the last week’s members only L4 qualifies. Its $100 splits 65% to Friends and Family and 35% to Winter Edit. This arithmetic cannot measure incremental lift.

## 4. From a question to an answer

```mermaid
sequenceDiagram
    actor U as Learner
    participant A as Typed dispatcher
    participant P as Rule planner
    participant G as RDF metadata
    participant D as DuckDB
    participant V as Controls
    U->>A: Ask a retail question
    A->>P: Validate the request
    P->>G: Resolve labels, aliases and dependencies
    G-->>P: Canonical metric, owner and source runs
    alt Ambiguous or unsupported
        P-->>U: Clarify or abstain
    else Permitted intent
        P->>V: Check release, fiscal close, totals and journal
        P->>D: Approved expression and parameterized filters
        D-->>P: Rows for the selected grain
        opt Featured member event ranking
            P->>V: Match recorded Ontop and fresh RDFLib bindings
        end
        P-->>U: Verified result or qualified hold with evidence
    end
```

Try `Why did online net sales decline last week?`. Vocabulary lookup selects `net_sales`. The driver operation keeps the Online filter, removes the single-week filter and groups by fiscal week. It needs observations in both weeks. Gross sales contribute −$160, lower discounts +$10 and lower credits +$40. Together they explain the change from $210 to $100. An answer without independent causal evidence must stop there.

**Verified** means the defined controls passed for this fixture. **Qualified** withholds the numeric answer when a control fails. **Ambiguous** asks for a definition or period. **Unsupported** declines unknown, restricted or incompatible combinations. A missing physical receipt can stop the tool entirely. The deterministic grammar, test data and contract list are intentionally small. There is no model-generated SQL or self-assigned confidence score.

## 5. From evidence to a reversible cutover

```mermaid
stateDiagram-v2
    [*] --> Legacy
    Legacy --> Inventoried: Record reports
    Inventoried --> Adopted: Check publications
    Adopted --> Parallel: Compare both weeks
    Parallel --> Approved: Finance accepts differences
    Approved --> Certified: Steward confirms policy
    Certified --> Partial: Move one consumer
    Partial --> Complete: Move remaining consumers
    Complete --> Deprecated: Steward checks dependencies
    Deprecated --> Retired: Operator retires old routes
    Partial --> Adopted: Roll back
    Complete --> Adopted: Roll back
    Retired --> Adopted: Restore legacy routes
```

The [desk](../meridian/desk.py) serializes local decisions in SQLite, checks the expected sequence number and links each entry to its predecessor and evidence digest. The digest covers the revision, source records, journal, dashboard definitions and control results. A second tab with an old sequence must reload. New evidence requires review. The policy proposal, impact review and activation require all consumers to have moved. A policy revert restores sale-date reporting. A full rollback restores the legacy routes and starts a fresh parallel review.

This is a teaching simulation. It changes the values routed in the desk. It never drops SQL views, moves external dashboards or grants actual access. The hash chain helps catch accidental edits, and someone with write access to the file could replace it. The [worksheet](migration-worksheet.md) names decisions that still need a real owner.
