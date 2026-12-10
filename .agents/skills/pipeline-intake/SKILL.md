---
name: pipeline-intake
description: Turn a local source sample and reporting question into an approved, executable pipeline contract. Use for a new pipeline or a change in business meaning.
---

# Pipeline intake

Start with the owner's question and a few representative input rows. Identify one source record, the fields that identify it across deliveries, and what a reader should learn from one output row. A sample with unique values can suggest a key. The owner or source specification establishes its scope.

Ask one question at a time about the unresolved decision most likely to change an output. Use two plausible outcomes and the actual rows when possible. For example, if two machines report a reading with the same sequence number, ask whether each machine starts its own sequence. If a stable key returns with a different value, establish how the owner expects it handled. Use existing decisions directly.

## Draft and approve

Draft new products as version 2 YAML, preserving contract column order. Read the [contract format](../../../docs/contracts.md) for the input types, key rules, supported adapter options and example structure. Choose the adapter that matches the actual delivery. The local SQLite adapter snapshots an ordinary table. The local Pub/Sub adapter reads a captured NDJSON envelope per line. Use a golden example from `examples/golden/` only if it clarifies a field.

Write the input columns and key, transformation in plain language, output columns and key, and hand-calculated example outputs into the draft. An example should discriminate between plausible implementations. For a per-machine peak, give one machine two different readings, then give another machine a reading that changes the fleet-wide peak. Record the expected result for each machine. Show the owner the grain, units, duplicate and conflict behavior, and example outputs. Identify any capability the requested behavior would require beyond the current contract format.

## Build the approved agreement

When a build is authorized, run `./pipe --workspace DIR build NAME --contract FILE` and retain the job ID. `NAME` is the pipeline ID in the contract. The command registers the contract, runs the bounded coding and verification loop, and applies the accepted SQL to the workspace. For a requested background workflow, use `create NAME --contract FILE`, then `run NAME`, `status JOB`, and `apply JOB` after acceptance, all in the same workspace.

Report the receipt and application state. Where ingestion is requested, run `ingest NAME INPUT DB` and inspect the returned delivery in that database. For a paused build or delivery discrepancy, use [Pipeline diagnostics](../pipeline-diagnostics/SKILL.md).
