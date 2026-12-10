---
name: pipeline-diagnostics
description: Trace a local delivery, verification scenario or build job to diagnose a discrepancy, establish publication status, or choose a scoped SQL repair.
---

# Pipeline diagnostics

Use the route that produced the result. A verifier may deliberately reject an input or interrupt a publication. Judge that delivery against its scenario's expected outcome. Acceptance covers a SQL candidate in disposable databases. Application installs it in the workspace. Ingestion publishes data to the named DuckDB file.

## Find the evidence

Run the following subcommands with `./pipe --workspace DIR` using the original workspace. `NAME` is the contract ID, `JOB` identifies a build, and `RUN` is one delivery ID.

| Starting point | First lookup | Follow the evidence |
|---|---|---|
| Ingestion into `DB` | `runs NAME --database DB` | `logs NAME --database DB --run RUN`. Prefer the ID from `ingest`. The database lets `runs` check the transaction's publication marker. |
| Standalone `verify` | `runs NAME --journal JOURNAL` using the path in its result | `logs NAME --journal JOURNAL --run RUN`. Match the scenario and delivery to the verifier result. |
| Build or background job | `status JOB` | Check the status, attempt and candidate revision. Use `runs NAME --job JOB --attempt N` and `logs NAME --job JOB --attempt N --run RUN` for that attempt. Attempt zero evaluates the starting candidate. |

Read the first failed rule for the matching run and compare it with the preceding successful stage. Keep counts for this delivery separate from totals accumulated across replays. For example, a malformed field rejected in raw points to a source row. If two distinct keys enter trusted and only one survives, inspect the trusted query's deduplication key. A SQLFluff error points to a model path, rule and line before a delivery starts. For a blocked job, read `detail`. After correcting a terminal failure, launch `run NAME --request NEW_REQUEST` to get a fresh job for the approved contract.

For an interrupted publish stage, use `runs NAME --database DB` against the actual target to reconcile the transaction marker. If only the incomplete journal is available, report publication as unconfirmed. Give the user the failed expectation, its effect on the output and the action that follows from the evidence.

## Isolated coding turn

Use the supplied contract, model paths, candidate SQL, failed receipt, clarification and matching delivery summary. The controller supplies these in the prompt. For a new pipeline, use the contract and its examples to write the missing queries. Return complete SELECTs for the affected models. Trusted reads raw and refined reads trusted. Version 2 exposes refined to analysts. A legacy version 1 contract also declares a publish query reading refined. Preserve declared fields, types, key and ordering of columns.

Return `repair` with the proposed SQL when the declared model edits can resolve the failure. Use `needs_input` for a business decision missing from the agreement, stating the smallest question that distinguishes the outcomes. Use `blocked` for an adapter, input or runtime problem outside the editable models. Include the relevant rule and observed mismatch when available. The controller runs independent verification for each new candidate.
