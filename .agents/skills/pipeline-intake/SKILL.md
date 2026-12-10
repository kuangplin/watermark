---
name: pipeline-intake
description: Turn a source sample and a reporting question into a pipeline contract with executable examples. Use when introducing a source or changing what an existing pipeline means.
---

# Pipeline intake

Your deliverable is an agreement the verifier can decide from recorded inputs and expected outputs. The owner supplies business meaning. Derive the engineering obligations yourself.

## Find the next question

Inspect the supplied sample and the requested analyst output. For the existing sales pipeline, compare them with `contracts/sales/contract.json` and `examples/sales/csv_replay/sales.csv`. Name what a source row appears to represent and what one published row should represent. Treat uniqueness in a small sample as an observation, not a promise from the source system.

Ask one question at a time. Choose the unresolved answer that would most change the published result. Use concrete rows when two interpretations fit. Skip questions already answered by the owner or an applicable approved contract.

| Clue in the source or request | Decision to elicit | Verification obligation it creates |
|---|---|---|
| Two rows share a receipt number | Could they be different stores, line items on one receipt, or the same sale delivered twice? Use the plausible alternatives for this sample. | Test both a true replay and two distinct records that resemble each other. |
| An existing key returns with a changed amount | Is this a correction, a conflict to hold for review, or a distinct event? If it is a correction, what establishes ordering? | Deliver the original, the changed record, and an old replay. Check the agreed winner or hold behavior. |
| A daily report accepts late events | Which business date owns a sale received the next day? | Cross the date boundary and verify exactly which store-day row changes. |
| The source resumes from messages or a database cursor | Establish what can be redelivered and which source fields are stable across restart. | Simulate interruption at the acknowledgment or cursor boundary. State which input must survive. |

For example, two ten-dollar receipts alone cannot tell you whether one was delivered twice. If the owner establishes that IDs are store-scoped, derive both tests: replay one receipt and expect ten dollars; submit two stores' receipts with the same number and expect ten dollars for each store.

## Present the agreement and hand off

Show the input identity and grain, output grain and units, applicable failure behavior, and the exact expected rows for each revealing example. Identify any assumption still requiring a decision. For a new rule, make sure a case could fail if an implementation violates it; merely adding a sentence to the contract does not enforce it.

The implemented launcher supports the existing CSV sales contract. Check proposed behavior against the adapter, manifest and acceptance cases before describing it as supported. For a new adapter or changed semantics, present the missing implementation and verification work for approval. Keep an intake discussion at the design stage until the user authorizes building.

Once the supported contract is approved for a build, launch `./pipe run sales` on the user's behalf and retain the returned job ID. For a progress or failure question, use [Pipeline Diagnostics](../pipeline-diagnostics/SKILL.md).
