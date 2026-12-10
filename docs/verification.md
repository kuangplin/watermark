# Verification and engineering standards

A contract case is an acceptance test written as data. The owner supplies an ordered sequence of deliveries and the expected published rows after the final delivery. The harness creates temporary source files from those rows. Ordinary ingestion reads the file passed to the CLI. Changing an example CSV has no effect on verification unless the contract cases also change.

## Select the check

| Question | Command from the repository root | Evidence |
|---|---|---|
| Does the factory and the installed model code follow the static rules? | `./pipe --workspace DIR check NAME` | Structured diagnostics and a process exit status. Omit NAME to check every registered pipeline. |
| Does this workspace's current SQL implement the approved cases? | `./pipe --workspace DIR verify NAME --seed 42` | Passed scenarios, first failure, seed, diagnostics and a delivery journal when delivery tracing started. |
| Which candidate can the job install? | `./pipe --workspace DIR status JOB` | A local verifier receipt tied to the exact candidate snapshot and approved bundle. An accepted receipt permits guarded installation with apply. |
| Does the factory itself catch regressions? | `.venv/bin/python -m unittest discover -s tests -v` | Source, architecture, engineering standards, verification, controller and factory behavior tests. |

## Follow one example

In the equipment contract, the first delivery contains two independent north readings at 12 °C and one south reading at −1 °C. The next delivery repeats one north ID. Four typed raw rows should be retained, three distinct facts should survive in trusted, and two site summaries should be published. North should have count two and peak 12. An implementation that groups input by temperature drops a real reading. One that counts every arrival counts the resend. Both are wrong even if all SQL is valid and the output has two rows.

During a build, the agent initially sees the missing-model receipt. It proposes missing SQL. The controller snapshots it and calls the local verifier in a separate process. Approved examples and the expected values stay in the pinned bundle. If the candidate fails, the next turn receives the failed scenario and the available evidence. The operator can reproduce the input ordering with the same verifier version, contract, candidate and seed.

## Gates and investigation

| Gate | What it enforces | First place to investigate |
|---|---|---|
| Repository Python and import boundaries | Ruff checks Python errors and selected conventions. The architecture check flags concrete adapter dependencies imported by the execution core. | The reported file, line, column and rule. |
| SQL standards and graph | Pinned SQLFluff rules check the declared models. The planner requires one supported SELECT per stage, reading its immediate predecessor. | Model path, parser error or forbidden table/function. |
| Retention, required types and identity | The raw batch is typed as declared. Counts and row values match all deliveries, including duplicates. Trusted facts match the distinct input rows at the agreed key. | The land/raw/trusted events and the failed quality rule. |
| Business semantics and output grain | A fresh connection inspects the ordered column schema and keyed results in refined (and the separate published table for version 1). These must match the independently approved rows. | The first expected-versus-actual difference. Check the grouping, units, filters or cast. |
| Replay and ordering | Reorder distinguishable deliveries and their rows, then replay a batch. Recheck raw multiplicity and the expected final output. | Source identity, dependence on arrival order, and the trusted query. |
| Rejection and publication | Malformed input must fail for the expected reason. A conflicting key is exercised when the fixture has a mutable non-key value to vary. Previous committed results and markers must survive. | Rule, retained input, typed raw state and previous publication marker. |
| Version 2 handoffs | Run two raw deliveries before trusted finishes the first. Complete the newer refined run, then retry the older one. Its original input stays pinned and the newer analyst result survives. | Stage receipt, upstream snapshot and committed delivery. |
| Recoverability | A child exits immediately before publication commits. A separate reader checks the last visible output and marker. A retry must publish the expected values and one new marker. | Publication transaction, crash run ID and retry receipt. |

A passing standalone run verifies the SQL currently visible in the workspace. A passing job receipt additionally binds the verified candidate to the installation decision. Ordinary ingestion runs the runtime schema, key, grain and publication checks. It performs no comparison against a fixed list of expected analyst outputs for arbitrary new input.

## Choose cases that distinguish the business rule

Include examples for the conditions that change the answer. A source key that is only unique within a location needs examples with the same local ID in two locations. An average and a maximum can agree on a single reading, so include different values. For a filtered aggregate, include both qualifying and excluded records and define the outcome for a group with no qualifying records. Specify a separate empty-input case when the expected empty result matters.

The suite establishes correctness for the supplied examples, selected variations and the exercised failure points. It does not establish exhaustive business correctness, a throughput target, event-time freshness, production broker delivery guarantees or independent adversarial isolation of processes running under the same user. Keep claims about those properties tied to their own requirements and measurements.
