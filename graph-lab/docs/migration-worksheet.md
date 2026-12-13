# Report migration worksheet

[How to use this](migration.md) · [Practice in Meridian](http://127.0.0.1:8765/#meridian/desk)

Copy this file for one consumer. Attach the downloaded review when rehearsing. Leave unknowns visible and assign somebody to resolve each one. A saved worksheet is a discussion record. Real approval belongs in the organization’s access-controlled workflow.

## Decision and owners

| Question | Your answer |
|---|---|
| Which decision, report and audience are affected? | |
| Who owns the metric, source delivery, report and recovery? | |
| What would a wrong result cost? When must this period close? | |
| Which old consumers, extracts, formulas or manual steps are hidden downstream? | |
| Which business question stays out of scope? | |

## Contract in ordinary language

| Item | Definition and evidence |
|---|---|
| Metric name, version, synonyms and names to retire | |
| Unit, currency, sign, rounding and null policy | |
| One row represents… | |
| Keys, join direction, cardinality and missing matches | |
| Inclusions, exclusions and double-count risks | |
| Fiscal window, event time, posting time, late arrivals and restatement | |
| Additive dimensions, distinct counts, denominators and invalid splits | |
| Approved audiences, restricted fields and retention | |
| Independent control owner, source of truth and expected failure cases | |

## Parallel run

Freeze the old query and export, the candidate version, source run IDs, time of observation and control revision. Choose tolerances and minimum review cycles **before** seeing the result. Use at least one adverse example.

| Period and segment | Old | Candidate | Control | Candidate minus control | Explain the old difference | Accepted by |
|---|---:|---:|---:|---:|---|---|
| Ordinary close | | | | | | |
| Boundary or late correction | | | | | | |
| Duplicate or missing key | | | | | | |
| Smallest affected group | | | | | | |

- [ ] I can trace one dollar from the source record through every join.
- [ ] I checked population and keys as well as totals. Offsetting differences cannot hide.
- [ ] We know which historical periods change and which breakdowns disappear.
- [ ] We demonstrated a missing or stale input stops the answer.
- [ ] The owner reviewed every unexplained difference or held the change.

## Move and reverse

| Consumer | Previous route | New version | Move condition | Stop signal | Fallback and owner | Observed result |
|---|---|---|---|---|---|---|
| First pilot | | | | | | |
| Next dependency | | | | | | |
| Last export | | | | | | |

- [ ] Verify both routes before switching one consumer. Record the query and evidence IDs.
- [ ] Rehearse reversal, including which warning appears and how long recovery takes.
- [ ] Document which changes invalidate approval and who starts the next review.
- [ ] Confirm independent approval, role checks, monitoring and support handoff.
- [ ] Keep a restoration path through the agreed review window. Check dependency usage before retirement.

## Go or hold

**Decision and date** —

**Evidence and reviewer identities** —

**Known limitations and work still open** —

**Next review, owner and recovery deadline** —
