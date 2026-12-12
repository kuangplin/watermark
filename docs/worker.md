# Coding worker protocol, version 1

The controller orchestrates a build. A coding worker proposes SQL. The local verifier decides whether a candidate satisfies its approved contract. Select the worker at launch with `--worker-command` on `build` or `run`. Omitting it selects Codex. The argument is a JSON array of executable and arguments, so paths containing spaces remain one argument. Relative script arguments resolve from the job's candidate directory. Before each turn the controller copies the current snapshot's SQL there. The files named in `context.candidate` and the SQL in the request come from the same revision. Only edits returned in the JSON response are proposed for verification. Use absolute script paths for files elsewhere.

The command adapter resolves the executable at launch and stores the command with the job. It invokes it directly with a four-minute timeout and sends one UTF-8 JSON document to standard input.

```json
{"version":1,"task":"generate_sql","context":{"contract":{},"models":{},"quality_definitions":{},"required_inputs":{},"instructions":"...","sql_style":"...","candidate":{},"acceptance_failure":{},"approved_clarification":"","diagnostic_procedure":"..."}}
```

The empty objects above stand for the approved contract, the mapping of allowed table names to module paths, the allowed predecessor of each table, existing SQL keyed by path, and the last failed receipt. The worker may use any local or remote model compatible with its own configuration. It receives the contract examples and read-only layer definitions, including the SQL of declared custom quality checks. Use a trusted executable and grant it only the credentials and filesystem permissions it needs. The command adapter runs with the invoking user's permissions. The stored command identifies the executable path and arguments. Reproducibility of external binaries and model weights depends on how the operator pins them.

Return a single JSON object on standard output. Put diagnostic messages on standard error, recorded in the job log. Use `repair` with one or more complete SQL replacements keyed by allowed output table name. Use `needs_input` with a concrete question or `blocked` with a reason, and an empty edits array. For example:

```json
{"action":"needs_input","message":"Should a day with zero observations produce an output row?","edits":[]}
```

For a version 2 contract, the allowed edits are `trusted_NAME` and `refined_NAME`. Both map to `transform.sql` in the corresponding product folder. The approved bundle pins the layer metadata, DAGs, DDL, checks and raw transformation. The refined result is the analyst-facing table. Begin each SQL file with a `--` comment explaining its purpose, such as the trusted key or refined aggregation grain. Put each major clause on its own line and indent multiple projection targets on separate lines using four spaces. The verifier checks the same SQLFluff configuration for transforms, DDL and quality checks.

The controller validates the reply, writes the proposed modules to a snapshot, then launches the independent verifier. A worker exit, a malformed reply and exhaustion of the turn budget are visible as job blockers. Interruptions resume using the job's original command. Changing providers requires a new job.
