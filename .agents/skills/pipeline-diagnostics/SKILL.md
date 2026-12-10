---
name: pipeline-diagnostics
description: Trace a sales import, verifier scenario, or controller attempt to explain a discrepancy, determine publication status, and choose a repair, owner question, or blocker.
---

# Pipeline diagnostics

Identify what the user is asking about: a delivery into their database, a test scenario, or a coding job. A failed delivery may be the expected result of a passing test. An accepted candidate was tested in disposable databases; its receipt says nothing about deployment into the user's database.

## Find the matching evidence

| Starting point | Lookup | Decisive evidence |
|---|---|---|
| Direct import or scheduler | `./pipe runs sales --database DB`, then `./pipe logs sales --database DB --run RUN`. Prefer the run ID returned by ingest. | Stage events for that delivery. For an unfinished trace, the runs command consults the original DuckDB transaction marker. |
| Standalone verification | Take the journal from the verification output. Use `./pipe runs sales --journal JOURNAL`, then `./pipe logs sales --journal JOURNAL --run RUN`. | Match the named scenario and delivery to the enclosing verifier result. The conflict and crash cases deliberately interrupt normal publication. |
| Controller job | `./pipe status JOB` identifies state and candidate. Use `./pipe runs sales --job JOB --attempt N`, then `./pipe logs sales --job JOB --attempt N --run RUN`. | Read the receipt for the attempt in question. Attempt zero tests the original candidate. A later repair has a separate receipt. |

The isolated repair worker already receives the contract, candidate SQL, failed receipt, and available delivery evidence. Use those directly in that role. A missing journal or a failure before ingestion may leave only a verifier or controller error.

## Make the diagnosis actionable

1. Locate the earliest violated expectation for the matching delivery. Compare it with the last successful stage. Keep per-delivery counts separate from cumulative table counts. Six raw rows across two deliveries can be correct when three receipts were replayed.
2. Use the rule, expected and actual values, and field or source row when available. For a failed receipt-identity check, inspect the trusted model and its input keys. For a rejected CSV field, identify the input issue. For an ambiguous correction, identify the missing business decision.
3. Check publication separately. An open publish stage alone cannot establish commit or rollback. If the original database is inaccessible and the journal ends before completion, report publication as unconfirmed. Prior verified analyst data may still be available.
4. Give the user the observed result, its effect on the analyst, and the next action. For a status inquiry, inspection is sufficient. During an authorized repair, change the responsible model, reproduce the mismatch, and require full local acceptance for that exact candidate.

**Repair response boundary.** Return `repair` for a defect the permitted transformation SQL can fix, `needs_input` for a business decision the contract leaves open, or `blocked` for an external input, adapter, or infrastructure issue beyond that worker's scope. Include the evidence that distinguishes those cases.

Example: two distinct receipts enter trusted, one comes out, and the receipt-identity rule fails. That supports inspecting the deduplication key. By contrast, a malformed amount rejected in raw before trusted runs gives no evidence for changing deduplication.
