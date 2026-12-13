# Coverage and review checklist

[Project guide](../README.md) · [What executes](sequences.md) · [Operations](../Retail/department/README.md)

## Pick the right gate

| Command from Graph Lab | Scope |
|---|---|
| `.githooks/pre-commit` | Check staged whitespace, export the index, then run fast checks in isolation. Leaves the user's index and dist untouched. |
| `bash Retail/department/check.sh fast` | Check shell syntax, local guide links and anchors, Python and TypeScript types, the playground tests and benchmark, Vite build, 19 offline department tests and the Meridian offline gate. |
| `bash Retail/department/check.sh` | Run common checks, 26 department tests, the Meridian fresh build and MCP tests. Enforce at least 95% combined statement and branch coverage in each Python suite separately. |
| `bash Retail/department/check.sh browser` | Run the full gate and both Chrome regressions against a running local server. |
| `bash meridian/check.sh fast` | Run the focused Meridian format, mypy, workbook and offline Python checks. The root gate adds the TypeScript check and production build. |

The [workflow](../../.github/workflows/graph-lab.yml) is configured for the fast gate on pushes and pull requests. The parent hook dispatches the lab checks only when Graph Lab changes. Framework and lab coverage are measured separately. The hook uses the tracked [fixture](../Retail/department/fixture.json) and verifies the reviewed model and nine CSV digests. A temporary directory supplies an inert launcher path for the original signed runner. The offline checks need no configured Watermark checkout. A failed approval requires separate review.

From the parent Watermark directory run `./scripts/check-staged` and `./scripts/check-coverage`. A staged framework or semantic change runs the semantic, adoption and bundle suites. Its tests and percentages are independent of Graph Lab.

## Reproduce the checks

Use the prepared Mac with the [Watermark checkout, JVM and separate MCP environment](../meridian/README.md#build-the-complete-live-project). Install the root development dependencies and run npm ci. Run the checks serially while nobody else is refreshing the department workspace. The crash test stages a candidate and then performs a real retry. Fresh builds use disposable projects.

```sh
bash Retail/department/check.sh
```

Set AIRFLOW_PYTHON to the separate Airflow environment's Python executable to include scheduler type checks. For the real scheduler rehearsal follow the [operator guide](../Retail/department/README.md). Start server.py and use Node 24 and installed Chrome for the browser check.

```sh
node review.mts
node meridian/web/review.mts
```

## Meridian review matrix

The full local run on December 13, 2026 passed **24 offline tests and one live rebuild**. Combined statement and branch coverage was **98.83%** across 1,135 statements and 410 branch destinations. The separate checks passed all seven MCP tools and both browser widths. A clean install from the ZIP also passed the offline suite and **76 of 76** benchmark cases, including 14 expected refusals.

The [offline tests](../meridian/tests/test_offline.py) and [tool tests](../meridian/tests/test_tools.py) use disposable local DuckDB sources. The [live integration](../meridian/tests/test_live.py) adopts and publishes from an empty directory, with real CLI processes, fresh JDBC reads and a separate export. The [MCP check](../meridian/test_mcp.py) runs a real client and child server over stdio. The [browser regression](../meridian/web/review.mts) exercises all 13 screens at 1440 and 390 pixels, including the evidence download, switching a consumer, reloading and reversing the policy.

| What to prove | Reproducible check |
|---|---|
| Source discovery and releases | Recover a generated but unused scaffold. Compare all 28 published runs after an unchanged repeat. Hold missing keys, stale proofs, failed receipts, changed inputs, open incidents and unconfirmed publications. |
| Numbers and answer states | [76 questions](../meridian/golden.yaml) cover every one of the 39 total expectations, 23 additional questions and 14 named abstentions. A separate broken-journal test forces a qualified answer. |
| Dimensions | Execute all 292 individual metric and breakdown combinations. Reconcile additive totals. Check selected multi-dimensional filters, ratio values, distinct counts, missing periods and incompatible requests. |
| Independent control | Compare six sale lines by week, channel and category against the nine-entry Finance journal. Test a $10 move between weeks with the total held constant and a conversion formula error outside the sales model. |
| Graph evidence | Compare all ten Ontop and RDFLib bindings including duplicated identities and optional credits. Check the 28 reverse dependency results against independent expansion of the model lists. Reject stale IDs, broken shares, missing query logs and an empty CSV. |
| Faults | Run all 18 isolated changes and restore each fixture. A repair needs the original observation. Verify that the real control report stays unchanged. |
| Routing | Rehearse partial cutover, policy review, deprecation, retirement, reversal, conflicting tabs and edited history. A stale parallel review cannot authorize a switch. |
| Tools | Exercise the seven read-only MCP operations and a refused dimension. Reject unexpected request fields, invalid roles, bad hosts and oversized bodies on the loopback endpoint. |

The [Meridian coverage configuration](../meridian/coverage.ini) measures the application Python, including the planner, verifier, staging logic and decision rules. It excludes tests, the separate Python 3.12 MCP bridge, SQL, generated files, TypeScript and Watermark internals. The 76 questions are deterministic regression cases on a fixed fixture. The same expected totals also drive the runtime checks. They do not estimate performance on unseen questions.

The separate Watermark run passed 277 tests and measured 89.93% combined coverage overall and 97.20% for the project package. Local staged checks used temporary Git indexes, leaving the actual index alone. The lab workflow runs the offline checks in GitHub Actions.

## Department store coverage

The original nine department tests covered **70%** of combined statements and branches. The expanded 26-test suite covered **96.76%**. Coverage.py counted 320 executable statements and 112 branch destinations in the final Python modules. Eleven statements and three branch destinations were missed. The configuration includes subprocesses and excludes tests and the generated warehouse project. This percentage says nothing about browser line coverage, SQL plan performance or the external Watermark repository.

| Department module | Combined coverage | Evidence |
|---|---:|---|
| contracts.py, gate.py, graph.py | 100% each | Typed contracts, approval checks, compilation and graph validation |
| run.py | 99% | Actual Ontop query, aggregation, reconciliation and crash recovery. The defensive non-string group-label path was missed. |
| publish.py | 96% | Fresh build, rerun and failed CLI. Resume from a partly scaffolded product and the direct script entry point were missed. |
| schedule.py, mac_runner.py | 0% in this suite | Separate Airflow run log (Retail/department/scheduler.log) records a successful scheduled execution. |

## Department store failure scenarios

| What could go wrong | What the tests do | Expected behavior |
|---|---|---|
| A fresh project depends on existing files | Bootstrap in a temporary directory and repeat | Nine identical deliveries and no extra commands on replay |
| A broken command leaves the caller in the wrong directory | Simulate failed init | Abort and restore working directory |
| A join silently multiplies or drops rows | Duplicate a campaign, remove a customer, reuse a key name | Reject before aggregation |
| A refund changes the wrong period | Move a credit across the cutoff, post one before sale, change event dates | Restate only the original cohort or reject impossible dates |
| A contract cannot be evaluated | Use an unknown operator, dependency cycle, invalid ratio or unmapped input | Reject the candidate |
| A report is incomplete | Remove a dimension, repeat a segment, remove a binding or change a value | Withhold publication |
| Binding identity is inconsistent | Repeat a refund or change gross on the same line | Reject conflicting evidence |
| Access or publication status changes | Simulate PII, stale data, review mismatch, wrong run, changed CSV or mid-run release change | Refuse the result |
| Ontop exits or leaves no SQL evidence | Simulate process failure or missing plan | Surface an error |
| Two writers race or a process crashes | Hold the lock and kill a test process before rename | Preserve previous bytes, then succeed on retry |

See [department tests](../Retail/department/test_department.py) and [bootstrap tests](../Retail/department/test_publish.py). Some negative scenarios inject mock CLI responses. The success path uses real DuckDB, Watermark and Ontop.

## Other checks

* [Browser regression](../review.mts) checks all nine totals, eight grouping options including Total, every evidence tab and the query ID after a real refresh. The final request deliberately returns malformed JSON data. The UI must preserve the prior report and show an error.
* [Playground unit tests](../test_lab.py) check inference, the verified answer and duplicated calendar rows. [Benchmark](../evaluate.py) checks 60 deterministic questions including ambiguity and rejection. Equal East and West fixtures cannot detect swapped region labels.
* Strict mypy checks the root lab, benchmark, server, root tests, Watermark bridge, Meridian and department Python. Airflow files need the optional separate environment. Strict TypeScript checks the department and Meridian screens and their browser tests. Earlier JSX screens and the standalone Watermark-Lab tutorial are outside these type checks. Dynamic RDF and SQL still need execution checks.

The older three-product workspace needs a separate Python 3.12 environment for MCP. From the project root, run these checks with mypy 1.19.1 installed in both environments.

```sh
cd Retail
../.venv/bin/python -m mypy --strict build.py changes.py tools.py
../Watermark-Lab/.agent/bin/python -m mypy --strict --python-version 3.12 rehearse.py agent.py tools.py
```

## What remains unvalidated

1. **Partial bootstrap.** Meridian covers interruption after scaffolding. A real process kill between two layer commits, across all 28 products, is still a separate exercise.
2. **Data diversity.** Meridian covers overlapping promotional credit, dated tiers and late refunds. Additional cases include unattributed sales, multiple currencies, daylight-saving boundaries and a non-Monday calendar.
3. **Independent controls.** The synthetic journal checks detailed sales. It does not independently audit every label in all 292 splits, all filter combinations or the correctness of every non-sales source.
4. **Operations.** Exercise worker loss after rename, multiple hosts, a network filesystem, simultaneous ingestion and a real producer arriving late. Local atomic rename and a file lock cover only a single machine.
5. **Trust and scale.** Test managed reviewer identity, per-user permissions, concurrent workloads, query plans and budgets against realistic data volumes. The disposable local test signature and small fixture cannot validate these.
