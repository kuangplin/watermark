# Build the hourly store returns pipeline
- [x] Approve Draft 8 for implementation
  Owner approved hourly incremental capture, a transactional SQLite outbox and per-line corrections.
- [x] Implement and verify correction semantics
  First red test: the parser rejects the corrections policy. Policy tests now pass for winning revision, source timestamp ordering, identical repeats, and measured conflict rejection preserving published rows. Zero totals are verified in the product step.
- [x] Capture incremental changes and recover safely
  Eight capture regressions passed, including real process exits on either side of the raw commit, concurrent pulls, frozen retries, retention expiry and backlog measurement.
- [x] Build the store source and product layers
  Source and transform regression tests passed. The original transform counted seven Downtown kettle units where four were expected. The corrected transform returns four. The static product check passed. Independent product verification passed all 19 checks, including both named rejections and replay after cancellation.
- [x] Connect scheduling and independent acceptance
  Install the hourly raw DAG and downstream handoffs. Cross-check winners with an independent reference calculation. The independent oracle passed its tests. The first promotion exposed a missing rule name in the trusted conflict receipt. After the fix, the same rejection case passed. Both hourly scheduler integration runs passed against SQLite, and Airflow started the installed hourly delivery.
- [x] Verify the installed pipeline and operational evidence
  Airflow ran raw, trusted and refined. The raw checkpoint reached 4 with zero backlog. DuckDB returned Downtown kettle 2, Downtown toaster 1, Uptown kettle 1. The local controller verified and installed the candidate. The equipment scheduled proof, 125 Python regression tests, the focused viewer/feed tests and both browser reporter tests passed.

## Approval and scope

Draft 8 is approved for implementation. Draft 7 below records earlier business decisions. The hourly incremental extraction and production-shaped recovery rules in Draft 8 supersede Draft 7’s full-snapshot design. Use UTC integer microseconds for source update ordering in the demo; retention duration and alert thresholds remain configurable deployment choices.

## Draft 7 — prior design

**Outcome.** One analyst row per store and product, with total returned units. Source is a local SQLite snapshot. The owner confirmed a parent return with individual child lines. For the demo, use a stable line number within each return. A line is identified by store, return ID and line number. Proposed line fields also include product, quantity, revision and source update time. Key scope, replay and winner ordering are agreed. Proposed time representation: UTC integer microseconds to give both engines the same ordering.

| Layer | Implementation and constraint | Failure and evidence |
|---|---|---|
| Raw | Retain the input snapshot and decode required typed fields. Preserve repeated observations. | Malformed quantities or missing identifiers fail decoding. Record the input row and field and leave downstream unchanged. |
| Trusted | For each store, return ID and stable line number, select the highest revision, then latest source time. Collapse exact repeats. | Conflicting payloads at an identical ordering key flag the delivery. Show the failed rule and keep the prior committed report. |
| Refined | Sum winning quantities by store and product. Keep a previously reported store/product row when its last active line is cancelled; its total is zero. Commit after checking one row per group and reconciling units to trusted. | A mismatch or interrupted commit keeps the previous report visible. Verify through a fresh connection. |

**Multi-line acceptance example.** Downtown return 101 has line A with one kettle and line B with one toaster. Correct the kettle quantity to two. The report for this return must contain two kettles and one toaster, including after replay. Line A keeps its identity across the correction. Only line A advances to revision 2. Line B remains at revision 1, including when the next full-table snapshot delivers both lines again.

**Cancellation acceptance case.** After Downtown 101 line A reaches revision 2 with two kettles, revision 3 sets its quantity to zero. Downtown 102 still contributes one kettle, and 101 line B still contributes one toaster. Replaying revision 2 must leave those totals at one kettle and one toaster.

**Omission acceptance case.** Downtown 101 line B has one toaster. The next snapshot omits B while updating line A. The report still includes one toaster. A later winning revision for B with quantity zero cancels it. Assert that the refined report contains exactly one Downtown/toaster row with total zero after cancellation and after replay of the older one-toaster snapshot. A missing row fails this test.

**Implementation scope.** Register a versioned YAML contract and product manifest; author each layer’s DAG, DDL, transform and checks. The current trusted verifier expects immutable facts. Add an explicit correction policy and independent winner verification while retaining the existing immutable default. This is a framework change as well as a new product.

**Acceptance.** Exercise the Downtown and Uptown examples above, equal-revision timestamp ties, reverse arrival order, missing fields, an interrupted refined transaction and a retry pinned to its original snapshot. Inspect stage operations, counts, conflict evidence and the commit marker. The local SQLite → DuckDB run establishes local behavior. Deployment acceptance requires executing the actual GoogleSQL in an isolated BigQuery dataset.

**Decisions to review.** Confirm timestamp precision, scheduling cadence and conflict disposition before finalizing the tests.

**Approval record.** Owner reviewed Draft 7 and endorsed the design. Timestamp precision and scheduling cadence still require confirmation. Subsequently approved in Draft 8.

## Draft 8 — hourly incremental capture (owner review)

This revision supersedes Draft 7’s full-table extraction and schedule discussion. Run raw at the start of every UTC hour. Trigger trusted and refined after successful upstream commits. The hourly run reads all changes since the last committed cursor, including any backlog from missed hours.

Proposed SQLite source: maintain an append-only change table with a strictly increasing, durable change ID. Record each insert or correction in the same SQLite transaction as the return-line edit. Express cancellations as quantity-zero changes. For the first run, start at cursor zero if the log includes the complete history; otherwise bootstrap existing lines and capture a matching cursor in one consistent source snapshot.

At run start, bind the lower cursor and a consistent upper change ID. Capture rows in (lower, upper] in change-ID order. Bind the batch to its delivery, including an empty batch. Serialize cursor advancement per source. Persist the new cursor with raw’s durable commit, or reconstruct it from that commit receipt. A retry reuses the bound range. A trusted failure retries from the committed raw handoff. Keep the source log available through capture and fail explicitly if its retention boundary overtakes the cursor.

Change ID orders extraction only. Business winners are still determined per store/return/line by revision, then store update time. Preserve zero totals, explicit cancellations, and tied-conflict behavior.

New acceptance cases: identical update times across the cursor boundary, late old revisions appended with new change IDs, a missed hour, an empty hour, an edit after the upper bound was pinned, and a crash before or after the raw commit. Confirm the source can expose a transactional change log or equivalent durable cursor. Existing SQLite adapter reads full tables; incremental capture requires adapter and checkpoint work. Source timestamp precision remains proposed. Implementation approved.

### Production-shaped source and recovery boundary

Model a store with a returns header, current return lines, and a separate append-only change table (transactional outbox). For this SQLite source, use database triggers on line inserts and updates to record the complete new line revision in the same transaction. Simulate cancellations as quantity-zero updates; prevent hard deletes that would bypass the agreed cancellation policy. Watermark reads the source using read-only access. Transactional capture is a source capability to verify with the owner of a real system.

Use the committed change ID as the extraction cursor under SQLite's serialized writer semantics. An hourly run freezes its upper bound; newer writes continue in the next batch. Bootstrap existing lines and the initial cursor from a consistent snapshot if historical changes are unavailable. Log retention needs an explicit lowest resumable cursor. If capture falls behind it, fail visibly and require reconciliation before resetting the cursor. A jump between allocated change IDs alone does not establish data loss.

Before approval, include proofs for an aborted source edit (neither current row nor event changes), two edits between polls, overlapping runs, process death across the raw/checkpoint boundary, downtime and catch-up, and retention expiry. Operations should expose last captured ID, last successful poll time, backlog and oldest pending change age. An empty successful poll is distinct from an offline store. Retention duration and alert thresholds remain deployment choices.
