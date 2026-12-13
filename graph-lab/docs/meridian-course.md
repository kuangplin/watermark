# Meridian field guide

[Start the lab](../README.md#start-with-meridian) · [Runbook](../meridian/README.md) · [Migration guide](migration.md)

Work through one lesson at a time or use the index to revisit a concept. The exercises use synthetic data. Predict the outcome before opening the answer. A running local server is required only for the interactive links.

This workbook and the in-app guide share [one source](../meridian/lessons.yaml). Regenerate it with `.venv/bin/python -m meridian.course --write`.

1. [One label, four numbers](#lesson-1)
2. [The grain of a join](#lesson-2)
3. [An independent ledger](#lesson-3)
4. [Discover a warehouse](#lesson-4)
5. [Keys and cardinality](#lesson-5)
6. [Adopt in place](#lesson-6)
7. [Commit and publication](#lesson-7)
8. [A product contract](#lesson-8)
9. [Historical attributes](#lesson-9)
10. [Governed calculations](#lesson-10)
11. [Ratios and distinct counts](#lesson-11)
12. [Stock and movement](#lesson-12)
13. [Sharing promotion credit](#lesson-13)
14. [RDF and shared identifiers](#lesson-14)
15. [OWL inference and SHACL](#lesson-15)
16. [R2RML mapping](#lesson-16)
17. [Ontop reformulation](#lesson-17)
18. [Three graph strategies](#lesson-18)
19. [Agent tools and evidence](#lesson-19)
20. [Diagnose and repair](#lesson-20)
21. [Parallel reporting](#lesson-21)
22. [Version and rollback](#lesson-22)

<a id="lesson-1"></a>

## 1. One label, four numbers

A dashboard label is a claim about meaning. Sales reports ticket prices. Merchandising accounts for discounts. Marketing joins refunds. Finance keeps a signed journal. The reports can all refresh successfully and still disagree. The first migration task is to preserve those definitions and name the decision each supports.

**[Open the exercise](http://127.0.0.1:8765/#meridian/legacy)**

Compare all four bars for both weeks. Switch to Nov 23–29 and find the team that suddenly agrees with Finance. Write down a reason the agreement could be temporary.

**Which total includes the original ticket prices without deductions?**

- **A** · $665
- **B** · $810
- **C** · $730

<details>
<summary>Check your answer</summary>

**B** · The six gross amounts sum to $810. Discounts account for $80 and refunds for another $65.

</details>

<a id="lesson-2"></a>

## 2. The grain of a join

Grain describes what one row represents. A sale line can have several credits. Joining a line directly to its credits changes the result to one row per matching credit. Summing line-level dollars at that grain repeats the charge. Group credits by line before joining them back.

**[Open the exercise](http://127.0.0.1:8765/#meridian/legacy)**

Choose both weeks, select Marketing and trace L5. Compare the two joined rows with the three journal entries. Calculate each result on paper.

**How much does L5 contribute when counted correctly?**

- **A** · $255
- **B** · $140
- **C** · $115

<details>
<summary>Check your answer</summary>

**C** · The customer paid $140 and received $25 in credits. The legacy rows add to $255 because they repeat the $140 charge.

</details>

<a id="lesson-3"></a>

## 3. An independent ledger

A second query using the same source can repeat a missing record or a mistaken business rule. Finance supplies signed entries in a separate database. Compare at a fine enough level to detect offsetting errors. The journal is a deliberately independent teaching fixture, so it still requires human agreement about policy.

**[Open the exercise](http://127.0.0.1:8765/#meridian/operations)**

Open Reconciliation and inspect L1 and L4. Follow the Control SQL tab and identify a field the journal supplies without joining the sales tables.

**Which control catches two offsetting mistakes in different weeks?**

- **A** · Compare each line and week
- **B** · Compare the grand total alone
- **C** · Count dashboards

<details>
<summary>Check your answer</summary>

**A** · Moving $40 between weeks leaves the two-week total unchanged. The original line and fiscal period locate the discrepancy.

</details>

<a id="lesson-4"></a>

## 4. Discover a warehouse

Discovery reads database metadata, counts values and parses old view definitions. These are clues to business intent. A column may be unique today by accident. The migration owner has to confirm the key, time meaning and downstream consumers.

**[Open the exercise](http://127.0.0.1:8765/#meridian/warehouse)**

Select purchases and inspect Profile, then Legacy views. Find the view that depends on sales_dashboard and trace it to the physical tables.

**What evidence is enough to propose a candidate key?**

- **A** · A dashboard title
- **B** · Every observed row has a distinct populated value
- **C** · The column ends in amount

<details>
<summary>Check your answer</summary>

**B** · Observed uniqueness supports a proposal. Establish that the business promises future uniqueness before writing a contract.

</details>

<a id="lesson-5"></a>

## 5. Keys and cardinality

A foreign key on a sale points to one receipt, while one receipt may contain many lines. Counting distinct receipts and counting lines answer different questions. Matching names alone can propose the wrong direction. A missing parent can remove a sale through an inner join.

**[Open the exercise](http://127.0.0.1:8765/#meridian/warehouse)**

Select refunds. Compare the proposed targets of line_id with the reviewed relationship on the product screen. Inspect the key for R2 and R3.

**How many lines does a single refund identify here?**

- **A** · Exactly one
- **B** · Every line on the receipt
- **C** · At least two

<details>
<summary>Check your answer</summary>

**A** · Both R2 and R3 reference L5. Each individual credit has one parent even though the parent can have many credits.

</details>

<a id="lesson-6"></a>

## 6. Adopt in place

A small first step is to take a stable delivery from an existing source. Watermark reads a DuckDB table in key order and freezes the bytes of a bounded release. The teaching contracts preserve the source records. This keeps the legacy report available while the replacement is developed.

**[Open the exercise](http://127.0.0.1:8765/#meridian/pipelines)**

Select purchases and inspect Source, Raw and CLI history. Compare the number of rows. Look for the explicit synthetic declaration in the adoption command.

**What happens when someone later edits the source?**

- **A** · The old release changes immediately
- **B** · All reports are silently republished
- **C** · A new reviewed delivery is needed

<details>
<summary>Check your answer</summary>

**C** · The publication points to the captured delivery and its verified contract. Later source changes require a new decision.

</details>

<a id="lesson-7"></a>

## 7. Commit and publication

A transaction commits work for a stage. A consumer also needs a successful refined report and a publication marker for the same run. An intermediate stage can say pending after its local write succeeds. This separation lets an operator retry downstream work without claiming that a partly built product is ready.

**[Open the exercise](http://127.0.0.1:8765/#meridian/pipelines)**

Follow one live release from Raw to Trusted and Refined. Compare the check names, run ID and publication state. In sample mode inspect the recorded refined output.

**What authorizes the lab to read the final report?**

- **A** · A raw table exists
- **B** · The pinned run and its committed publication match
- **C** · A transform file exists

<details>
<summary>Check your answer</summary>

**B** · The runtime checks the active report, matching run and row count before trusting the selected snapshot.

</details>

<a id="lesson-8"></a>

## 8. A product contract

A data product promises an interface, an owner, a grain and a response to bad input. Its dependants should know which columns are stable and which changes need migration. The lab publishes physical products separately so a sales team can rely on returns without maintaining the returns ingestion job.

**[Open the exercise](http://127.0.0.1:8765/#meridian/products)**

Compare the purchases and refunds products. Inspect their owners, keys, tests and parent links. Identify which team should investigate a missing credit.

**Who owns the refunds product?**

- **A** · Digital
- **B** · Merchandising
- **C** · Finance

<details>
<summary>Check your answer</summary>

**C** · Finance owns refunds. Sales owns the purchase lines that those credits reference.

</details>

<a id="lesson-9"></a>

## 9. Historical attributes

A current customer attribute can rewrite history on a dashboard. The membership product uses a start-inclusive, end-exclusive validity interval. Joining the sale date to exactly one interval preserves the tier the shopper held at purchase time. Product assignments and costs follow the same rule.

**[Open the exercise](http://127.0.0.1:8765/#meridian/metrics)**

Select net sales with Tier at sale as the breakdown. Compare C1 in the customers and membership products. Find the November 30 change.

**Which tier applies to C1 on November 24?**

- **A** · Silver
- **B** · Gold
- **C** · Guest

<details>
<summary>Check your answer</summary>

**A** · The Silver interval ends on November 30. The Gold interval begins that day. Joining only on customer ID duplicates the sale.

</details>

<a id="lesson-10"></a>

## 10. Governed calculations

The model defines which rows may contribute. The metric defines the aggregation, unit, owner and mathematical inputs. A compiler turns these approved names into a query. It can reject a cycle, an incompatible grain or an unsupported dimension before exposing a misleading result.

**[Open the exercise](http://127.0.0.1:8765/#meridian/metrics)**

Choose net sales, inspect Generated SQL, then open Model SQL. Locate the credits grouping and the three metric components. Try the Member filter.

**What is member net sales in the second week?**

- **A** · $305
- **B** · $100
- **C** · $205

<details>
<summary>Check your answer</summary>

**B** · T3 contributes $100 from a member. The two lines of T4 contribute $205 from a guest.

</details>

<a id="lesson-11"></a>

## 11. Ratios and distinct counts

Average order value is net sales divided by distinct qualifying receipts. A basket may contain several categories. Adding category order counts counts some baskets twice. Ratios must be recomputed from the numerator and denominator for the selected population. A zero denominator produces an undefined result.

**[Open the exercise](http://127.0.0.1:8765/#meridian/metrics)**

Choose Orders by Category, then switch to Total. Compare the sum of category counts with the total. Repeat with Average order value.

**How many distinct receipts are in the full window?**

- **A** · Six
- **B** · Eight
- **C** · Four

<details>
<summary>Check your answer</summary>

**C** · The category counts sum to six. Only four receipts exist. Dividing $665 by four gives an average order value of $166.25.

</details>

<a id="lesson-12"></a>

## 12. Stock and movement

Stock is a balance at an instant. Movement is a signed flow over an interval. Adding balances over time counts the same item on multiple days. The model restricts the stock metric to the latest close and reconciles that close against the previous snapshot and intervening movements.

**[Open the exercise](http://127.0.0.1:8765/#meridian/metrics)**

Select Stock on hand by Category, then inspect Net movement. Check why Fiscal week is absent from the stock breakdown list.

**What is the closing stock after 27 opening units and one net unit of movement?**

- **A** · 28 units
- **B** · 55 units
- **C** · 1 unit

<details>
<summary>Check your answer</summary>

**A** · The current balance is 28. Adding the opening and closing snapshots would produce the misleading 55.

</details>

<a id="lesson-13"></a>

## 13. Sharing promotion credit

A campaign links a promotion to an event. One line may participate in multiple campaigns. An allocation bridge records the approved share for each link. A complete allocation must sum to 100% per line. It describes attributed sales and provides no estimate of causal lift.

**[Open the exercise](http://127.0.0.1:8765/#meridian/compare)**

Compare the uncorrected SQL with the dimensional mart. Apply allocation weights. Identify which rule changes while the underlying sale remains fixed.

**What share belongs to Winter Edit for member line L4?**

- **A** · $100
- **B** · $35
- **C** · $65

<details>
<summary>Check your answer</summary>

**B** · Winter Edit receives 35% of the $100 line. Friends and Family receives the remaining 65%.

</details>

<a id="lesson-14"></a>

## 14. RDF and shared identifiers

RDF represents a statement with a subject, predicate and object. A stable IRI identifies a resource across tools. The graph uses different identifiers for a business metric, a SQL model, a product and a run. A literal such as Finance can label a property without becoming a physical table.

**[Open the exercise](http://127.0.0.1:8765/#meridian/knowledge)**

Select Net sales and open Triples. Read the owner statement aloud, then find the model and dimension links.

**In the net sales owner statement, which part is the predicate?**

- **A** · The net sales resource
- **B** · The Finance literal
- **C** · The owner property

<details>
<summary>Check your answer</summary>

**C** · The predicate names the relationship between the metric and its owner. RDF is the data model and Turtle is a way to write it.

</details>

<a id="lesson-15"></a>

## 15. OWL inference and SHACL

RDFS describes classes and property domains. OWL can infer an upstream dependency through intermediate models. The compiler follows the transitive dependsOn property. SHACL separately checks that expected statements exist in the recorded graph. A missing owner is a quality failure even if no logical contradiction follows.

**[Open the exercise](http://127.0.0.1:8765/#meridian/knowledge)**

Open Net sales → Impact and select Refunds. Find five owners for 28 metrics and inspect the reverse SPARQL. Now find the minimum count for an owner in SHACL. Try Missing metric owner in the failure lab.

**Which mechanism rejects an absent recorded owner?**

- **A** · A SHACL shape
- **B** · An inverse relationship
- **C** · A SQL index

<details>
<summary>Check your answer</summary>

**A** · The shape requires exactly one owner. The inference pass connects existing facts and cannot supply the missing business decision.

</details>

<a id="lesson-16"></a>

## 16. R2RML mapping

A triples map describes a logical table, a subject IRI template and predicate-object maps. A column can become a literal. A foreign key can become an IRI pointing to another entity. The same ID must produce the same IRI on both sides of the relationship.

**[Open the exercise](http://127.0.0.1:8765/#meridian/knowledge)**

Open R2RML for purchases. Find the SaleLine subject template, the gross column and the receipt link. Compare the object template with the receipts mapping.

**What turns the value L5 into a SaleLine resource?**

- **A** · A GROUP BY
- **B** · The subject IRI template
- **C** · The dashboard title

<details>
<summary>Check your answer</summary>

**B** · The template combines the class path and line_id. It gives other mappings a stable target without copying the sale into a graph database.

</details>

<a id="lesson-17"></a>

## 17. Ontop reformulation

Ontop accepts a graph pattern and looks up the mappings needed for its variables. It generates SQL, reads a relational result and constructs RDF bindings. A SELECT over a graph can still multiply rows. OPTIONAL preserves lines without refunds while producing multiple bindings for a line with several matches.

**[Open the exercise](http://127.0.0.1:8765/#meridian/virtual)**

Choose the amount variable. Follow it to refined_refunds.amount. Inspect SPARQL, the native SQL and the DuckDB plan. If installed, run Ontop and compare query IDs.

**How many bindings come from two allocations and two refunds on L5?**

- **A** · One
- **B** · Two
- **C** · Four

<details>
<summary>Check your answer</summary>

**C** · Each allocation matches each refund. Deduplicate by the correct identities before applying the weights.

</details>

<a id="lesson-18"></a>

## 18. Three graph strategies

The metadata graph retains contracts and lineage. The materialized graph repeats the fixture as facts for RDFLib traversal. The virtual graph reads facts through Ontop when queried. Compare their outputs at the same grain. Wall-clock time for a cold Java process includes work a warm query service would avoid.

**[Open the exercise](http://127.0.0.1:8765/#meridian/virtual)**

Inspect both binding sets and the verified member result. Compare the materialization time with query time and identify the work included in the Ontop measurement.

**Which graph answers who owns the products behind a metric?**

- **A** · The metadata graph
- **B** · Only a transaction graph
- **C** · Only a table of orders

<details>
<summary>Check your answer</summary>

**A** · Ownership and dependencies are metadata. Facts can remain in DuckDB while a small RDF graph supplies this context.

</details>

<a id="lesson-19"></a>

## 19. Agent tools and evidence

The local agent uses a constrained grammar and RDF vocabulary to build a typed intent. A deterministic tool validates dimensions and executes approved calculations. The evidence contains a query fingerprint, controls and lineage. An ambiguous question should prompt clarification. A forbidden or unmodeled request should be declined.

**[Open the exercise](http://127.0.0.1:8765/#meridian/agent)**

Ask why online net sales declined last week. Inspect the three signed contributions and compare their sum to the change. Then ask for revenue recently.

**What can the measured drivers establish?**

- **A** · A campaign caused the change
- **B** · The arithmetic contributions to the change
- **C** · An estimate of customer intent

<details>
<summary>Check your answer</summary>

**B** · Gross changed by −$160, lower discounts contributed +$10 and lower refunds contributed +$40. The net change is −$110. Causation requires additional evidence.

</details>

<a id="lesson-20"></a>

## 20. Diagnose and repair

A useful incident exercise changes a real input, observes a failed invariant and repeats the probe after recovery. Start by predicting the responsible layer. Use the smallest comparison that distinguishes the defect. Preserve the last confirmed report until the replacement passes.

**[Open the exercise](http://127.0.0.1:8765/#meridian/failures)**

Run Same total, wrong week. Compare the control totals and detailed rows, then restore the clean fixture. Repeat with the missing owner and renamed column cases.

**Which change can escape a grand-total check?**

- **A** · A credit is reassigned to another line
- **B** · A new $1 charge is added
- **C** · A $15 refund disappears

<details>
<summary>Check your answer</summary>

**A** · The reassigned credit changes attribution without changing total dollars. Comparing by line and week exposes the error.

</details>

<a id="lesson-21"></a>

## 21. Parallel reporting

Inventory downstream consumers and run both implementations on matching periods. Document why each old number differs. Finance accepts the business corrections, the steward certifies the contract, and an operator moves one consumer at a time. These are simulated roles. A real service would authenticate people separately.

**[Open the exercise](http://127.0.0.1:8765/#meridian/desk)**

Perform the inventory, publication check and parallel run. Switch roles for the two approvals. Move only Marketing and inspect the decision log.

**When can the team deprecate the legacy routes?**

- **A** · After the first matching total
- **B** · As soon as Marketing moves
- **C** · When every recorded consumer has moved

<details>
<summary>Check your answer</summary>

**C** · Sales and Merchandising may still depend on the old interface. Record every consumer before declaring the cutover complete.

</details>

<a id="lesson-22"></a>

## 22. Version and rollback

A policy change can leave the full-period total unchanged while moving dollars between weeks. Review the impact and supported dimensions before activating it. A semantic rollback changes the definition used by a consumer. Returning to a legacy route is a separate decision. Neither operation rewrites transaction history.

**[Open the exercise](http://127.0.0.1:8765/#meridian/desk)**

Move all consumers and retire the old routes. Propose, review and activate v2. Inspect both weeks. Restore v1, then restore legacy routes and check the log.

**Which weekly sequence uses the posting date for credits?**

- **A** · $360 then $305
- **B** · $400 then $265
- **C** · $430 then $380

<details>
<summary>Check your answer</summary>

**B** · The $40 L1 refund moves from the first sale week to the second posting week. Both policies sum to $665.

</details>

## Final rehearsal

Start with a reset learner and no solution visible. Explain why two reports match in the first week. Prove why L5 is $115. Reconstruct the member event split, show a physical column and a graph binding, then demonstrate one failed control, one partial cutover and one rollback. Show the decision log to a second learner.

A successful review names the authoritative system, business owner, unit, grain, time policy and evidence for each claim. It also identifies the remaining unknowns. Do not claim that an event caused a purchase from these data.
