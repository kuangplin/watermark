# Move one report at a time

[Project guide](../README.md) · [Worksheet](migration-worksheet.md) · [Field guide](meridian-course.md) · [How the code works](meridian-architecture.md)

Start with a decision somebody already makes. At Meridian the Monday meeting uses weekly net sales to decide which promotion to review. Sales, Merchandising and Marketing bring different numbers. The first deliverable is a reconciliation the four teams can explain, with the original reports still running.

## 1. Establish a baseline people can reproduce

Open [Legacy reports](http://127.0.0.1:8765/#meridian/legacy). Record the audience, SQL, last successful close, filters, spreadsheet edits and owner for every report. Preserve dated exports of both weeks. Ask who consumes a copy downstream. A hidden CSV export can keep a dashboard alive after its visible users have moved.

| Consumer | What its old report measures | Nov 23–29 | Nov 30–Dec 6 | Both | Difference from journal |
|---|---|---:|---:|---:|---:|
| Sales | Ticket price | $430 | $380 | $810 | +$145 |
| Merchandising | Amount charged after discount | $400 | $330 | $730 | +$65 |
| Marketing | Line amount repeated for each credit, less that credit | $360 | $445 | $805 | +$140 |
| Finance | Signed charges and credits grouped by sale date | $360 | $305 | $665 | $0 |

**Make the disagreement productive.** Sales has a valid gross measure. Merchandising needs the amount charged. Give these metrics their own names and keep them available. Marketing has an arithmetic defect. Two credits on L5 cause the $140 charge to appear twice. One matching week would have let the error through. Ask Finance to confirm the rule for late credits and the source of its journal. This fixture uses a separate, hand-entered file.

**Exit test.** Have someone trace the $145 Sales difference into $80 of discounts and $65 of refunds. Have another person show why Marketing’s $140 excess has a different explanation. Agree on what new evidence would change the decision.

## 2. Choose the smallest change that helps

The lab includes later layers so you can compare them against a simpler solution. An organization can stop at any row that meets its needs.

| What is hurting | First change worth making | Demonstrate it before investing further |
|---|---|---|
| Teams copy formulas between spreadsheets | Keep a metric glossary, one owner and a checked SQL view | A second analyst can reproduce both weeks and the L5 exception. |
| Flat exports lose history or arrive incomplete | Snapshot one named delivery with a key, rejection examples, run ID and close signal | Rerunning the same delivery is safe. An incomplete close is visible and blocks a new report. |
| Different reports need incompatible grains | Publish a sale-line mart, a separate payment fact and a separate stock snapshot | Two tenders do not multiply sales. Two closing balances do not become a flow. |
| Analysts keep rebuilding common calculations | Version named metrics, filters, dimensions and units | The same definition serves the dashboard and the agent. Invalid breakdowns fail explicitly. |
| Finding owners and downstream impact requires meetings | Add identifiers, ownership and dependency relationships | A query returns all 15 upstream products for net sales and a named contact for each. |
| Teams need graph-shaped inspection of live rows | Add bounded R2RML mappings and a tested SPARQL pattern | Check every binding against a small reference graph and reconcile the result with SQL. |
| Business users need self-service language | Add a constrained planner, named tools, evidence and example questions | Ambiguous, restricted and unanswerable questions lead to a safe, explainable response. |

In [Compare paths](http://127.0.0.1:8765/#meridian/compare), the first direct SQL gives two promotions $100 each. Apply the weights. Corrected SQL, a temporary sale-line mart, the semantic engine and the graph-assisted agent all recover $65 and $35. Each adds a different capability. Compare maintenance, traceability and failure detection too. The lab timings describe one execution on tiny data.

## 3. Agree on one metric contract

Frame the decision in plain language before editing [YAML](../meridian/model/bundle.yaml).

- Finance owns weekly net sales in USD. One row represents one sale line after all observed refunds for that line have been combined. The teaching feed contains only completed purchases.
- The sale-date rule restates the original sale week when a later refund arrives. Record the reporting cutoff so somebody can reproduce the version they saw.
- Loyalty tier, cost, territory and department come from the interval covering the sale. A row exactly at the old interval’s end uses the next interval. Reject overlap or a gap.
- Event credit is separate. For each line, positive shares sum to 100%. Credit can describe association. Incremental lift needs a credible comparison design and additional evidence.
- Weekly net sales support 13 breakdowns in the sales model. The posting-date measure supports only day and week. A dashboard that needs category cannot silently adopt the second policy.

Reuse [the worksheet](migration-worksheet.md) for a real candidate. Ask for a business-owned control independent of the transformation. A second SQL query based on the same missing source row cannot discover that omission.

## 4. Run both reports in parallel

In [Operations](http://127.0.0.1:8765/#meridian/operations), inspect each control and the two journal populations. In the [Migration desk](http://127.0.0.1:8765/#meridian/desk) change the **Act as** role to perform the next action.

| Participant | Exercise step | Real handoff to collect |
|---|---|---|
| Analyst | Inventory reports | Consumer list, old formulas and two frozen outputs |
| Engineer | Check publications | Source owner, key, data classification, build receipt, run ID, publication marker and expected close |
| Analyst | Run in parallel | Old, new and control for each week and each material segment. Explain offsetting errors. |
| Finance | Approve the differences | Explicit acceptance of corrections and separate names for still-useful measures |
| Steward | Certify the definition | Version, unit, grain, time policy, dimensions, exceptions, examples and support route |
| Operator | Move a consumer | Reversible route change for a single consumer and confirmation that both routes still work |
| Steward and operator | Deprecate, then retire | All consumers migrated, review window elapsed, recovery tested and owners informed |

The exercise compares exact dollar amounts for all six lines by week, channel and category. All nine controls must pass. **A zero unexplained difference is the goal.** The old dashboard can differ by an approved amount. Agree on rounding, late records, close windows and the number of parallel cycles with each real owner. Include a return crossing a close and a promotion overlap. Preserve the evidence IDs used during sign-off.

A change to the report definitions or source evidence invalidates the reviewed comparison. Before any switch, restart parallel review. After a switch, restore the old routes and repeat the review. During an actual migration, route users to an explicitly labeled last-good report if that is safer than a known-bad legacy calculation.

## 5. Rehearse the decision to stop

1. Move **Sales** only. Reload. Its weekly routed numbers are now $360 and $305. The other two consumers still show their legacy results. Try to retire the old routes. Which report still needs them?
2. Restore legacy routes. Repeat the parallel review, approvals and first switch. The local history keeps both attempts.
3. Move all three. Deprecate and retire the views. The exercise keeps the underlying data and SQL available for rollback.
4. As Finance, propose posting-date treatment. R1 refunds $40 on Dec 2 for a Nov 24 sale. The new weeks are $400 and $265. The total is still $665. As steward, review the lost breakdowns. As operator, activate v2 and then restore v1.
5. Download the Markdown review. Explain the business decision, the source revision, the weekly deltas and the recovery action without opening any source code.

**Tabletop incident.** In [Failure lab](http://127.0.0.1:8765/#meridian/failures) predict the failed control for “Same total, wrong week”. Run the experiment, inspect the changed rows and restore the fixture. The experiments use isolated copies and cannot poison the live desk. For a real incident, record the affected consumers, time of last good close, source revision and correction path. A rollback of report routing cannot undo a transaction or erase a bad delivery.

## 6. Translate the rehearsal into a pilot

This is an example schedule. Adjust the dates to the organization’s close cycle, evidence requirements and staff availability.

| Window | Owner and scope | Decision required to continue |
|---|---|---|
| Days 1–30 | Analyst and Finance inventory one report, agree on the decision, preserve the old definitions and reconcile two difficult periods | Can the team explain every material difference without a new platform? |
| Days 31–60 | Engineering and the business steward publish the minimum inputs, build the narrow contract, separate incompatible grains and test shadows | Do key, close, independent control, access and recovery checks hold for that consumer? |
| Days 61–90 | Operations moves one low-risk consumer, monitors the next closes and rehearses reversal | Do actual users confirm the corrected report? Can another operator restore it within the agreed window? |

Track unresolved dollar differences per period, close-to-availability time, consumers still on legacy routes, rejected queries by reason and time to recover. Measure whether the next team can reuse a contract without copying SQL. Add the next domain only when its ownership, keys and comparison policies are agreed.

**Before a production pilot**, replace the role picker with managed identities and independent authorization, establish privacy rules for every source and output, retain tamper-resistant evidence, enforce resource limits, test realistic data volumes and late arrivals, run the scheduler and recovery procedure on the target infrastructure, and record who can change each route. None of those operating controls are established by the synthetic lab.
