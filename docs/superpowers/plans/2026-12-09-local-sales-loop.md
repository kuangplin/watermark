# Local sales pipeline implementation plan

Build the CSV vertical slice using Python, SQLite job state, DuckDB, and the signed-in Codex CLI. A conversational approval starts one local job. The protected controller checks a candidate and may request bounded SQL edits. Inputs, acceptance rules and job records stay under local control. The live coding model uses the configured Codex service.

1. Define receipt identity, integer cents, business date, and accepted examples. Run the real adapter and transformations against disposable DuckDB databases. Verify replay, distinct equal amounts, cross-store keys, late arrivals, conflicts, and publication rollback.
2. Pin a trusted runner and contract for each job. Persist job transitions, candidate files and receipts. Implement local launch, status, resume and a separate candidate workspace. Test retries and terminal states.
3. Plant a realistic SQL defect in an isolated candidate. Require a failing verification, an actual model-generated repair and independent acceptance of its exact snapshot. Keep the baseline example useful throughout.
