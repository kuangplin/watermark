# Local pipeline factory

For a fresh checkout, start with the [lab setup skill](.agents/skills/lab-setup/SKILL.md). For an installed factory, use `./pipe --workspace DIR list` and keep the same workspace on subsequent commands. A fresh workspace has zero pipelines. Worked contracts live under `examples/golden/`.

| Task | Start here |
|---|---|
| Onboard, start or verify the scheduled lab | [Lab setup skill](.agents/skills/lab-setup/SKILL.md). Start here on a fresh checkout before using host-only commands. |
| Agree on a new source or change business meaning | [Pipeline intake](.agents/skills/pipeline-intake/SKILL.md), then the [contract format](docs/contracts.md) and [source semantics](docs/sources.md) as needed. |
| Build an approved contract | `./pipe --workspace DIR build NAME --contract FILE`. Retain the job ID and follow through to a receipt and application. The [runbook](docs/operations.md) covers background jobs and recovery. |
| Explain a failed check, rejected delivery or unknown publication | Follow [Pipeline diagnostics](.agents/skills/pipeline-diagnostics/SKILL.md) for the original route. Use [verification](docs/verification.md) for receipt interpretation. |
| Change a source, warehouse, execution rule or worker | Read the corresponding boundary in [architecture](docs/architecture.md) or the [worker protocol](docs/worker.md). |
| Install, test or walk through the equipment example | [README](README.md) |

Keep approved contracts in `contracts/NAME/contract.json`. The factory owns raw capture and typed rows. Group the three editable queries under `pipelines/{trusted,refined,publish}/NAME.sql`. Each reads its immediate predecessor.

Only a matching independent verifier receipt establishes acceptance. Surface a `needs_input` question and record an agreed clarification with `resume JOB --answer TEXT`. Changed business meaning calls for a revised agreement, approval and a new job.
