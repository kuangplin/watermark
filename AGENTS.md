# Operating the local pipeline factory

People and agents use the same `./pipe` CLI. Begin with `./pipe --workspace DIR list` to see what exists. Use the same workspace on subsequent commands. A fresh workspace has zero pipelines. `examples/golden/` holds optional sample contracts.

| Task | Start here |
|---|---|
| Turn a source sample and a reporting question into an agreement | [Pipeline intake](.agents/skills/pipeline-intake/SKILL.md) |
| Build from an approved contract | `./pipe --workspace DIR build NAME --contract FILE`. Keep the returned job ID and check its receipt. |
| Diagnose a job, failing check or delivery | [Pipeline diagnostics](.agents/skills/pipeline-diagnostics/SKILL.md) |
| Run the walkthrough or test the factory | [README](README.md) |

## Where changes belong

- `contracts/NAME/contract.json` records the approved business rules in the workspace. Read the [contract format](docs/contracts.md) when authoring one.
- Raw capture and typed rows are factory-owned. The editable SQL lives under `pipelines/trusted/`, `pipelines/refined/` and `pipelines/publish/` in the workspace, with one `NAME.sql` per layer. Each query reads its immediate predecessor.
- `adapters/` captures and decodes local inputs. `harness/` executes the layers, verifies candidates and records delivery evidence. `controller/` manages durable jobs, model turns, snapshots and receipts. `cli.py` exposes these operations through `./pipe`.

During an authorized build, the conversation agent launches the job and follows it through verification and application. Only an independent verifier receipt for that candidate establishes acceptance. A `needs_input` status carries the question to ask. Record the owner's answer with `resume JOB --answer TEXT` when it clarifies the approved agreement. A changed business rule needs a revised agreement, approval and a new job.

`factory_core/execution.py` defines the source, warehouse and trace ports. It owns the delivery sequence. The local composition in `harness/pipeline.py` supplies the concrete implementations. For a different coding runner, select the [worker adapter](docs/worker.md) when launching the job. New pipeline SQL and contracts do not select providers.
