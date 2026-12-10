# Watermark

For a fresh checkout, start with the [Watermark setup skill](.agents/skills/watermark-setup/SKILL.md). For an installed factory, use `./pipe --workspace DIR list` and keep the same workspace on subsequent commands. A fresh workspace has zero pipelines. Worked contracts live under `examples/golden/`.

For multi-step changes, follow the [work plan procedure](docs/PLAN.md). Start a separate local checklist for each task, record its path at handoff, and resume that same file. When reporting what the user sees, verify the title and steps in their open Work plan panel. The coordinating agent records evidence and removes its checklist after completion.

| Task | Start here |
|---|---|
| Onboard, start or verify the scheduled Watermark workspace | [Watermark setup skill](.agents/skills/watermark-setup/SKILL.md). Start here on a fresh checkout before using host-only commands. |
| Agree on a new source or change business meaning | [Pipeline intake](.agents/skills/pipeline-intake/SKILL.md), then the [contract format](docs/contracts.md) and [source semantics](docs/sources.md) as needed. |
| Build an approved contract | `./pipe --workspace DIR build NAME --contract FILE`. Retain the job ID and follow through to a receipt and application. The [runbook](docs/operations.md) covers background jobs and recovery. |
| Explain a failed check, rejected delivery or unknown publication | Follow [Pipeline diagnostics](.agents/skills/pipeline-diagnostics/SKILL.md) for the original route. Use [verification](docs/verification.md) for receipt interpretation. |
| Change a source, warehouse, execution rule or worker | Read the corresponding boundary in [architecture](docs/architecture.md) or the [worker protocol](docs/worker.md). |
| Change Watermark Console or its Airflow pane | [Console package](watermark_console/server.py) and [local environment guide](environment/README.md). |
| Install, test or walk through the equipment example | [README](README.md) |

Author new data products using version 2 YAML. Keep one approved contract in `contracts/NAME/contract.yaml`. Follow `pipelines/manifests/NAME.yaml` to `pipelines/{raw,trusted,refined}/NAME/layer.yaml`. Each layer owns a DAG, DDL, transform and checks. The coding worker implements the trusted and refined transforms. Analysts query refined. Legacy version 1 pipelines retain their original interfaces.

Only a matching independent verifier receipt establishes acceptance. Surface a `needs_input` question and record an agreed clarification with `resume JOB --answer TEXT`. Changed business meaning calls for a revised agreement, approval and a new job.
