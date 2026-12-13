# Verification and engineering standards

In a [pipeline project](projects.md), `build` checks the expanded files and SQL. `verify NAME` exercises the candidate in disposable warehouses. `verify NAME --env local` reads the deployed report and requires the current package, visible rows and release ID to agree. The [project regressions](../tests/test_project.py) exercise the real launcher. The [format tests](../tests/test_delimited.py) also read hand-authored source bytes independently of the fixture writer.

A contract case is an acceptance test written as data. The owner supplies an ordered sequence of deliveries and the expected published rows after the final delivery. The harness creates temporary source files from those rows. Ordinary ingestion reads the file passed to the CLI. Changing an example CSV has no effect on verification unless the contract cases also change.

## Four moments for feedback

| Moment | Command or trigger | Evidence |
|---|---|---|
| While editing | `./pipe --workspace DIR check NAME` | Diagnostics against working files. Ruff checks Python. SQLFluff checks product DDL, transformations and quality SQL in every layer. The product checker validates metadata, required files and allowed SQL dependencies. |
| Before a Git commit | `./scripts/check-staged`, also invoked by the installed Git hook | Diagnostics against an isolated copy of the index. For example, staging a new rule in YAML while leaving its SQL untracked blocks the commit. Stage the missing dependency and retry. |
| Before installing proposed SQL | Independent local verifier launched by the build controller | A receipt tied to the approved bundle and candidate, covering business examples, named rejection fixtures, replay, handoffs and recovery. |
| On each delivery | CLI ingestion or an Airflow layer task | Schema and product rules run against the proposed rows. A failed rule rolls back the layer and records its name and stage in the journal. |

## Set up the development checks

From the checkout root on macOS or Linux, use Python compatible with the pinned DuckDB release (the tested Mac uses Python 3.9) and install Node.js with npm on your PATH. Install the formatter versions recorded in the Python requirements and npm lockfile, then install the local Git hook.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt -r requirements-format-assets.txt -r requirements-typecheck.txt -r requirements-coverage.txt
npm ci --ignore-scripts
./scripts/install-git-hooks
./scripts/format-code
```

`./scripts/format-code` checks tracked and unignored authored source. Use `./scripts/format-code --write` to apply formatting in the working copy. The console's HTML, embedded JavaScript and CSS, JavaScript assets and JSON use Prettier. Shell entry points, hooks and the environment assignments use shfmt. YAML accepts the factory’s canonical PyYAML output directly. Prettier formats the remaining authored YAML, including its comments and flow-style fixture rows. Dockerfiles and Docker ignore files use LF line endings with a single final newline. The bundled markdown-it distribution retains its upstream bytes.

Python modules, classes, and functions (including private helpers and test methods) require descriptive docstrings. The checker reads the Python syntax tree and reports the definition and line. Every authored SQL file starts with a `--` purpose comment. Blank headers, suppression directives, and placeholders such as TODO fail. A reviewer still checks the explanation against the behavior. Product approval also checks every declared SQL file. The [dependency map](architecture.md) explains the permitted static import directions.

Git stores hook configuration locally. Use `./scripts/check-staged` to reproduce a hook failure with the index intact. After fixing the working copy, stage the correction before rerunning the hook. Verification and delivery run independently of Git.

## Run the regression suite

Run these commands from a Git checkout after installing the tools above.

```sh
./scripts/check-types
./scripts/check-coverage
node --test tests/test_airflow_reporter.cjs
```

The [coverage script](../scripts/check-coverage) runs Python test discovery once and combines parent and subprocess traces. The first report covers all framework Python in the checkout, including unexecuted modules, the CLI, Console server, plugins and developer checks. Tests and demo products are excluded. The second report focuses on `watermark_project/`. The coverage percentage combines executable statements and branch destinations. CI requires 88% overall and 95% for the project package. Read the missing lines for the module you changed. A passing percentage alone says little about the correctness of its assertions.

For a quick feedback loop, run `.venv/bin/python -m unittest discover -s tests -p test_release_evidence.py -v`. The [project tests](../tests/test_project.py) run commands, rejection data and SQL copied directly from [onboarding](../ONBOARDING.md). The [scheduler tests](../tests/test_project_scheduler.py) restore deployed files after author folders are unavailable. The [Console tests](../tests/test_console_routes.py) exercise the local HTTP server. The Node tests check reporter behavior. For browser interactions or actual scheduled deliveries use the [browser checks](../tests/browser/README.md) and [live setup proof](setup.md). JavaScript execution and container processes are outside the Python percentage.

## Test-driven agent changes

Start with an observable failure in a focused regression test or approved data case. Verify the failure names the behavior under change. Record the command and failure, implement the change, rerun the same case, and keep it green during refactoring. A passing test on the first run shows existing behavior; it does not demonstrate a repair. Git checks the staged files and cannot establish when a test was written.

The product controller verifies the baseline candidate before proposing edits. A failed baseline produces a receipt for the worker. All attempts in the same job use the same replay seed. An unchanged SQL proposal consumes a worker turn and retains the original failure for the next attempt. When a repaired candidate passes, its receipt links the preceding failure by attempt, candidate and failed gate. For a missing model the initial failure can establish only that the module is missing. Approved row examples and named rejections exercise the business behavior once a complete candidate exists.

## Select the check

| Question | Command from the repository root | Evidence |
|---|---|---|
| Does the factory and the installed model code follow the static rules? | `./pipe --workspace DIR check NAME` | Structured diagnostics and a process exit status. Omit NAME to check every registered pipeline. |
| Does this workspace's current SQL implement the approved cases? | `./pipe --workspace DIR verify NAME --seed 42` | Passed scenarios, first failure, seed, diagnostics and a delivery journal when delivery tracing started. |
| Which candidate can the job install? | `./pipe --workspace DIR status JOB` | A local verifier receipt tied to the exact candidate snapshot and approved bundle. An accepted receipt permits guarded installation with apply. |
| Does the factory itself catch regressions? | `.venv/bin/python -m unittest discover -s tests -v` | Source, architecture, engineering standards, verification, controller and factory behavior tests. |

## Follow one example

In the equipment contract, the first delivery contains two independent north readings at 12 °C and one south reading at −1 °C. The next delivery repeats one north ID. Four typed raw rows should be retained, three distinct facts should survive in trusted, and two site summaries should be published. North should have count two and peak 12. An implementation that groups input by temperature drops a real reading. One that counts every arrival counts the resend. Both are wrong even if all SQL is valid and the output has two rows.

During a build, the agent initially sees the missing-model receipt. It proposes missing SQL. The controller snapshots it and calls the local verifier in a separate process. Approved examples and the expected values stay in the pinned bundle. If the candidate fails, the next turn receives the failed scenario and the available evidence. The operator can reproduce the input ordering with the same verifier version, contract, candidate and seed.

## Gates and investigation

| Gate | What it enforces | First place to investigate |
|---|---|---|
| Repository Python standards | Ruff checks Python errors and selected conventions. | The reported file, line, column and rule. |
| SQL standards and graph | Pinned SQLFluff rules check all declared product SQL files, including raw, DDL and quality checks. The planner requires one supported SELECT per stage, reading its immediate predecessor. | Model path, parser error or forbidden table/function. |
| Retention, required types and identity | The raw batch is typed as declared. Counts and row values match all deliveries, including duplicates. Trusted facts match the distinct input rows at the agreed key. | The raw and trusted events and the failed quality rule. |
| Business semantics and output grain | A fresh connection inspects the ordered column schema and keyed results in refined. These must match the independently approved rows. | The first expected-versus-actual difference. Check the grouping, units, filters or cast. |
| Replay and ordering | Reorder distinguishable deliveries and their rows, then replay a batch. Recheck raw multiplicity and the expected final output. | Source identity, dependence on arrival order, and the trusted query. |
| Rejection and publication | Malformed input must fail for the expected reason. A conflicting key is exercised when the fixture has a mutable non-key value to vary. Previous committed results and markers must survive. | Rule, retained input, typed raw state and previous publication marker. |
| Version 2 handoffs | Run two raw deliveries before trusted finishes the first. Complete the newer refined run, then retry the older one. Its original input stays pinned and the newer analyst result survives. | Stage receipt, upstream snapshot and committed delivery. |
| Recoverability | A child exits immediately before publication commits. A separate reader checks the last visible output and marker. A retry must publish the expected values and one new marker. | Publication transaction, crash run ID and retry receipt. |

Passing verification reports include versioned column lineage for raw, trusted and refined. The artifact records direct value edges and conservative row-control edges, such as filtering, grouping and ranking criteria. It includes a fingerprint of the exact contract and transforms, but no SQL, fixture values or diagnostic text. Read the stage edges in order to trace a refined column back to the source; a declared pipeline source also records the upstream product, layer and same-name columns. Unresolved SQL is marked `unknown`, not dependency-free. This static metadata is not an access control or evidence of which input snapshots a specific delivery actually read.

A passing standalone run verifies the SQL currently visible in the workspace. A passing job receipt additionally binds the verified candidate to the installation decision. The local ingest commands verify the frozen product against approved examples in a separate process, then run the runtime schema, key, grain and publication checks on the real input. It performs no comparison against a fixed list of expected analyst outputs for arbitrary new input.

## Choose cases that distinguish the business rule

Include examples for the conditions that change the answer. A source key that is only unique within a location needs examples with the same local ID in two locations. An average and a maximum can agree on a single reading, so include different values. For a filtered aggregate, include both qualifying and excluded records and define the outcome for a group with no qualifying records. Specify a separate empty-input case when the expected empty result matters.

The suite establishes correctness for the supplied examples, selected variations and the exercised failure points. It does not establish exhaustive business correctness, a throughput target, event-time freshness, production broker delivery guarantees or independent adversarial isolation of processes running under the same user. Keep claims about those properties tied to their own requirements and measurements.

For scheduling and retry tests specifically, run `.venv/bin/python -m unittest discover -s tests -p test_product_schedule.py -v`. The scheduling suite exercises the release installer. The test modules for file watching, SLA monitoring and alerts exercise arrivals, deadlines and delivery to notification channels.

## Directory README standard

Each maintained directory has a README with a `Directory map` or `File map` level-two heading and a Markdown table. Each direct file and directory gets a relative link and a short explanation of its responsibility. The README itself is implicit. Product-layer guides list individual custom check files in their layer's table. The upstream Markdown renderer and ephemeral work plans are indexed by their parent.

Run `./scripts/format-code` while editing to check working files and maps together. The installed Git pre-commit hook runs the identical map rule against the exported index, including additions, deletions and renames. Stage the map alongside its source change. Human review checks whether the explanation accurately describes behavior.

## Documentation impact

After each change, walk the affected user workflow against its current guide. Compare the examples, expected output and recovery instructions with the new behavior. Update the relevant prose in the same change. When it remains accurate, record the reviewed paths and why in the local work plan.

`./scripts/format-code` checks the following reference sections. `./scripts/check-staged` performs the same comparison using the source and Markdown blobs exported from Git's index.

| Interface | Source | Guide |
|---|---|---|
| Pipe subcommands, argument names, required flags, types, choices, defaults and mutually exclusive options | The parser built by `cli.py` | [Operations](operations.md#pipe-command-reference) |
| Contract mapping objects, required and optional field names, and supported column types | Literal `mapping` declarations and `TYPES` in `harness/contracts.py` | [Contracts](contracts.md#contract-field-reference) |
| Launcher variables and defaults | Top-level shell assignments of the form `name=${WATERMARK_NAME:-default}` in `watermark` | [Setup](setup.md#launcher-environment-defaults) |

The [reference generator](../harness/documentation_impact.py) reads the selected `cli.py` from source and calls `parser()` without dispatching a command. This picks up even a single-digit change to a default made immediately after the last check.

For `DOC_INTERFACE_DRIFT`, run `.venv/bin/python -m harness.documentation_impact --write`, inspect the resulting tables, edit any affected instructions, then stage the guide alongside its source and rerun the gate. Refreshing changes only the marked sections. Reviewers assess business meaning, examples, UI behavior, conditional runtime configuration and operational consequences that these declarations cannot express.

## Staged semantic contracts

Changes to project commands, the launcher, DuckDB or Ontop adapters, requirements, the gate or the associated tests run three suites from the exported index. [Semantic fixtures](../tests/test_semantic.py) cover registry behavior. [Bundle tests](../tests/test_bundle.py) check source discovery, grain, filters, dependencies, R2RML and RDF. [Adoption](../tests/test_adoption.py) runs the CLI in a disposable DuckDB project. No JVM or existing warehouse is required. A missing, empty, skipped or failing suite blocks the commit with SEMANTIC_TESTS. Stage the fix and retry. To exercise each suite in your working copy run the following commands.

```sh
for suite in semantic bundle adoption
do
    .venv/bin/python -m unittest discover -s tests -p "test_${suite}.py" || exit 1
done
```
