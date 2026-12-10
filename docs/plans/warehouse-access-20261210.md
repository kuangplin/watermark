# Coordinate warehouse readers and writers

- [x] Reproduce overlap in both process orderings with a console preview and product writer.
  Baseline: .venv/bin/python -m unittest tests.test_product_runtime.ProductRuntimeTests.test_reader_writer_process_orderings failed because the console reader exited while the writer was open, and the adapter lacked read_only.
- [x] Centralize the lock, migrate warehouse callers and document the protocol.
  The adapter owns the sidecar, all production opens use it and example queries use the same path.
- [x] Run the focused tests and relevant runtime and console gates.
  Both subprocess orderings passed, 48 runtime, schedule and console tests passed, and scripts/format-code returned an empty diagnostics list.
