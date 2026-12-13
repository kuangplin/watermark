# Watermark

## When asked to set everything up

From this checkout run `./watermark setup` with a long timeout. Use [complete local setup](docs/setup.md#complete-local-setup) and the [setup skill](.agents/skills/watermark-setup/SKILL.md). This is a single local command. Do not manually create the examples or install another checkout. Check the final verification line and HTTP response. Report URLs, publication versus replay mode, counts, MCP command, scheduled receipts and shutdown instructions. Leave services running unless asked to stop. If Docker is blocked, keep the verified lab available and report the specific remaining dependency. Never substitute replay for a failed live build or reset existing data.

In a project containing `watermark.yaml`, use the [project workflow](docs/projects.md). Edit `pipelines/NAME/` and keep the generated `.watermark/` tree private. Run `watermark build NAME` and `watermark verify NAME` after edits. Check the active report with `watermark verify NAME --env local` after deploying and running. The workspace instructions below apply to the lower-level `./pipe` interface.

For a fresh checkout, start with the [Watermark setup skill](.agents/skills/watermark-setup/SKILL.md). For an installed factory, use `./pipe --workspace DIR list` and keep the same workspace on subsequent commands. A fresh workspace has zero pipelines. The runnable equipment example lives under `demo/equipment/`.

For multi-step changes, follow the [work plan procedure](docs/PLAN.md). Create the local checklist at intake, before the first pipeline design question. Start a separate local checklist for each task, record its path at handoff, and resume that same file. When reporting what the user sees, verify the title and steps in their open Work plan panel. The coordinating agent records evidence and removes its checklist after completion.

| Task | Start here |
|---|---|
| Onboard, start or verify the scheduled Watermark workspace | [Watermark setup skill](.agents/skills/watermark-setup/SKILL.md). Start here on a fresh checkout before using host-only commands. |
| Plan a new pipeline or revise its meaning (review the plan, then request separate build approval) | [Pipeline intake](.agents/skills/pipeline-intake/SKILL.md), then the [contract format](docs/contracts.md) and [source semantics](docs/sources.md) as needed. |
| Build an approved contract | `./pipe --workspace DIR build NAME --contract FILE`. Retain the job ID and follow through to a receipt and application. The [runbook](docs/operations.md) covers background jobs and recovery. |
| Explain a failed check, rejected delivery or unknown publication | Follow [Pipeline diagnostics](.agents/skills/pipeline-diagnostics/SKILL.md) for the original route. Use [verification](docs/verification.md) for receipt interpretation. |
| Change a source, warehouse, execution rule or worker | Read the corresponding boundary in [architecture](docs/architecture.md) or the [worker protocol](docs/worker.md). |
| Change Watermark Console or its Airflow pane | [Console package](watermark_console/server.py) and [local environment guide](environment/README.md). |
| Install, test or walk through the equipment example | [README](README.md) |

Author new data products using version 2 YAML. Keep one approved contract in `contracts/NAME/contract.yaml`. Follow `pipelines/manifests/NAME.yaml` to `pipelines/{raw,trusted,refined}/NAME/layer.yaml`. Each layer owns a DAG, DDL, transform and checks. The coding worker implements the trusted and refined transforms. Analysts query refined.

For a behavior change or bug fix, first write or select a focused test for the intended behavior. Run it on the current implementation and confirm it fails for the expected reason. Record the failing command and observation in the task plan, make the smallest implementation change, and rerun that same test. Once green, refactor as needed and run the broader gates. If the current code already satisfies the new test, record that evidence and avoid a gratuitous code change. For a pipeline product, agree on expected rows and named rejections before authorizing the SQL build. Keep those expectations fixed during repair.

While editing a product, run `./pipe --workspace DIR check NAME` and fix the reported files and stages. Before committing, use `./scripts/check-staged` on the actual index. Include a named rejection case when a rule must reject a specific input. Reproduce failures with the same workspace and gate. See the [four feedback gates](docs/verification.md#four-moments-for-feedback).

Only a matching independent verifier receipt establishes acceptance. Surface a `needs_input` question and record an agreed clarification with `resume JOB --answer TEXT`. Changed business meaning calls for a revised agreement, approval and a new job.

Give typed Python functions complete signatures and run `./scripts/check-types` across the checkout.

Before handing off a code change, run `./scripts/format-code` and the relevant product checks. Add purposeful docstrings to Python modules, classes and functions, and a leading comment explaining the intent of each SQL file. Keep these explanations with generated files and proposed worker queries. After formatting, rerun the focused behavior tests.

Keep dependency direction explicit when adding shared modules. Put product-independent rules behind the boundaries in [architecture](docs/architecture.md). Supply infrastructure dependencies at the application entry point. Use `./scripts/format-code` to check the import rules alongside formatting and documentation.

When adding, moving or removing a source file, update the directory README’s linked file map in the same change. Product-layer maps refresh at registration and verified model installation; keep author notes outside the managed block.

After each change, review the instructions, examples and reference material used by the people affected. Update the relevant guide, skill, runbook or product README in the same change when behavior, ownership, setup, diagnostics or recovery differs. Check existing narrative claims even for edits to existing files. Record the reviewed paths and the result in the task plan. For governed interface changes, refresh the reference sections and rerun the working-tree and staged checks described in [verification](docs/verification.md#documentation-impact).
