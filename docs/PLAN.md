# Verify Watermark’s scheduled deliveries and operator views

- [x] Pin verified SQL, contract, and input to each scheduled run
  Mutation and retry published 24. Corrupt contract, SQL, or input failed before any rows landed.
- [x] Reconcile publication status in the viewer and CLI
  Process exits before and after the real DuckDB commit produced matching status in both interfaces.
- [x] Follow the selected scheduled run through completion
  Three regression cases passed, including 20 newer manual runs and a failed selected run.
- [x] Bound memory use in binary table previews
  Eight 1 MiB payloads crossed into Python as eight integer lengths.
- [x] Remove the unused file-description panel
  Folder listings, source rendering, and Markdown previews passed the explorer check.
- [x] Apply Watermark’s palette to native Airflow
  A fresh container rendered the configured palette and opened the scheduled task logs.
- [x] Add the floating work plan to the actual viewer
  Dragged and minimized the panel, reopened at the same position, then reloaded alongside native Airflow.
- [x] Verify the combined changes in a fresh clone and restart Watermark
  All 50 tests passed. A fresh Airflow run recorded the pinned release and input, committed, and returned the expected rows.
- [x] Roll out Watermark naming across the checkout and local runtime
  Fresh and existing installations both verified their scheduled DuckDB rows through the renamed launcher. The existing delivery ID was preserved.
