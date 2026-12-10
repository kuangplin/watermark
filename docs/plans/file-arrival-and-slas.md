# File arrival, layer deadlines and product deadlines

- [x] Agree on file arrival policy.
  Each raw layer may declare the expected file for a scheduled interval. Late arrivals raise an alert and remain eligible. A hard cutoff explicitly fails that interval. A failed wait produces no downstream handoff.
- [x] Define and validate YAML for expectations.
  Product deadline measures scheduled interval to refined commit. Each layer can set a separate deadline relative to the scheduled interval or upstream commit. Use UTC instants, stable interval identity and explicit units. Default threshold behavior is alert only. Distinguish missing input, inaccessible storage, slow execution and missed handoff.
- [x] Materialize expected deliveries and watch for fully landed files.
  The monitor must detect a missed schedule even when no DAG task exists. Define the producer completion signal, such as atomic rename. Bind captured bytes to the interval for deterministic retries. After a restart, reconcile overdue intervals and completed deliveries.
- [x] Route SLA events through a shared alert port.
  One durable incident per product, interval, scope and rule. Record observed deadline, actual outcome and recovery. Persist notification intents together with transitions. Dispatch separately, track each destination, retry transient errors and use idempotency keys where supported. A channel failure must not change the delivery outcome. Keep credentials outside product YAML.
- [x] Prove behavior locally using a controlled clock and recording adapter.
  Cover on-time arrival, late arrival with recovery, hard cutoff, job never started, raw succeeded but trusted stalled, concurrent monitors, restart and failed notification followed by retry. Include the exact threshold boundary. Verify alert and recovery in the console and check each enabled channel with a test endpoint.
  Integrated test in the local Airflow container used a missing file, atomic rename, successful checked delivery, two recovered objectives and four journal notifications. The full run passed 157 Python tests; the new receipt timing case passed separately. Four browser checks and the live scheduled returns proof passed. External notifications used test transports.
