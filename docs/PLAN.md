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
- [~] Add the floating work plan to the actual viewer
  Checking dragging, minimizing, and live plan updates against the current four-pane screen.
- [ ] Verify the combined changes in a fresh clone and restart the live lab
  Acceptance requires a scheduler-created delivery, a matching commit, and the expected DuckDB rows.
