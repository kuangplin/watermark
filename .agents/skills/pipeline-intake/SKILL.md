---
name: pipeline-intake
description: Develop and review a pipeline implementation plan from a source sample and reporting question, then obtain separate authorization to build. Use for a new pipeline or a change in business meaning.
---

# Pipeline intake

Start with the owner's question and a few representative input rows. Identify one source record, the fields that identify it across deliveries, and what a reader should learn from one output row. A sample with unique values can suggest a key. The owner or source specification establishes its scope.

Ask one question at a time about the unresolved decision most likely to change an output. Use two plausible outcomes and the actual rows when possible. For example, if two machines report a reading with the same sequence number, ask whether each machine starts its own sequence. If a stable key returns with a different value, establish how the owner expects it handled. Use existing decisions directly.

## Draft the contract and implementation plan

For [project folders](../../../docs/projects.md), record the declaration, example rows and rejections together under `pipelines/NAME/`. Agree on all three before implementation.

Draft new products as version 2 YAML, preserving contract column order. Read the [contract format](../../../docs/contracts.md) for the input types, key rules, supported adapter options and example structure. Choose the adapter that matches the actual delivery. The local SQLite adapter snapshots an ordinary table. The local Pub/Sub adapter reads a captured NDJSON envelope per line. Use a golden example from `demo/` only if it clarifies a field.

Write the input columns and key, transformation in plain language, output columns and key, and hand-calculated example outputs into the draft. An example should discriminate between plausible implementations. For a per-machine peak, give one machine two different readings, then give another machine a reading that changes the fleet-wide peak. Record the expected result for each machine. Show the owner the grain, units, duplicate and conflict behavior, and example outputs. Identify any capability the requested behavior would require beyond the current contract format.

Create a task-specific floating work plan at the start of intake using the [work plan procedure](../../../docs/PLAN.md). Store the detailed design beneath the checklist in the same Markdown file. Give it a revision and review status so a new agent can resume the conversation.

Cover these topics in proportion to the product:
- Source shape, sample records, delivery semantics, identity and output grain.
- Per-layer DAGs, DDL, transformations, dependencies, handoffs and files to create or change.
- For scheduled products, agree on the product and layer completion deadlines relative to interval end. For a watched file, confirm the UTC filename pattern, atomic landing procedure, observation deadline and whether a late file should keep waiting or fail. Review the expected alert and recovery with the owner.
- Column requirements and any additional owner-defined quality rules. Record nullability in each layer’s schema and list any named custom SQL checks with their layer-local paths. For each consequential rule identify the stage, an example violation, expected disposition, and analyst-visible impact. For named rejection fixtures, choose a passing baseline case and an invalid delivery that reaches the intended check.
- Replay, correction order, late arrivals, partial failure and recovery. Include hand-calculated acceptance cases and the evidence that will establish success.
- Local and deployment-target verification, operational telemetry, assumptions, trade-offs, unsupported capabilities, and unanswered questions. Distinguish agreed decisions from proposals.

## Review, revise, then request implementation approval

Link the exact plan and walk the owner through it one decision at a time. Record each answer, revise affected stages and expected results together, and summarize what changed. A confirmation of one rule settles only that rule. Once consequential ambiguities are resolved, ask whether the complete revision is accurate. Record the owner's acceptance of that revision. Then ask separately for permission to implement that revision and record the answer. Resume from the saved review state after a handoff. A material design change reopens review. Until implementation is authorized, work on the plan and draft contract only. Defer registration, generation, scheduling and pipeline edits.

## Build the approved agreement

Before implementing SQL, freeze the approved examples, expected rows and named rejection fixtures. Use the baseline receipt to identify the intended failure. For a behavioral repair, rerun that same case after the edit and record both outcomes. For a fresh scaffold, distinguish a missing-file failure from a measured business-rule failure.

When a build is authorized, run `./pipe --workspace DIR build NAME --contract FILE` and retain the job ID. `NAME` is the pipeline ID in the contract. The command registers the contract, runs the bounded coding and verification loop, and applies the accepted SQL to the workspace. For a requested background workflow, use `create NAME --contract FILE`, then `run NAME`, `status JOB`, and `apply JOB` after acceptance, all in the same workspace.

Report the receipt and application state. Use `worker_turns` and `changed` to distinguish verification of existing SQL from worker activity and actual file changes. See the [build result fields](../../../docs/operations.md). Where ingestion is requested, run `ingest NAME INPUT DB` and inspect the returned delivery in that database. For a paused build or delivery discrepancy, use [Pipeline diagnostics](../pipeline-diagnostics/SKILL.md).
