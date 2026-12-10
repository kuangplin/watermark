# Browse SLA incidents and history
- [x] Verify filtered bounded cursor traversal against concurrent inserts.
  .venv/bin/python -m unittest tests.test_sla_monitor.MonitorTests.test_status_pages_bound_history_and_exclude_later_insertions failed because status_page was missing on baseline, then passed.
- [x] Implement the ledger query and console controls.
- [x] Verify browser controls, formatting and focused tests.
  Chrome tested the actual Console HTTP endpoint with 1,000 SQLite records; 40 shown, next page and recovered filter verified. Browser regression passed, format-code returned zero diagnostics, and focused test passed after formatting.
