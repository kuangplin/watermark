---
name: watermark-setup
description: Onboard a fresh checkout, start or resume the local Watermark workspace with Airflow, open Watermark Console, and verify a scheduler-triggered DuckDB delivery.
---

For "set everything up" or full onboarding, first read [complete local setup](../../../docs/setup.md#complete-local-setup). Run `./watermark setup` once from the repository root, allow time for downloads and 41 publications, then check the final status and URLs. For Graph Lab only use `./watermark setup lab`. A sample is opt-in. Report the actual mode and any partial result. Do not replace an existing container or enable global MCP permissions. Use the individual scheduler steps below for scheduler-only requests and recovery.

For a separate project containing `watermark.yaml`, use the [project guide](../../../docs/projects.md). Use `watermark serve` to schedule only its verified releases. Keep an existing demo instance intact.

Start at the checkout containing the [Watermark launcher](../../../watermark). Read [setup and recovery](../../../docs/setup.md) for the host-specific path. The [runtime manifest](../../../environment/versions.env) is the version authority. The container route uses its own Python. Changing the host interpreter does not fix an image issue.

1. Identify the host OS and architecture, Docker context, and whether a *local* engine responds. On an Apple Silicon Mac with no runtime, use the repository installer. Reuse existing local Docker when appropriate. Keep user workloads on their existing contexts.
2. Start Watermark with `./watermark up`. For unattended verification, set `WATERMARK_OPEN=0` and use the printed local URL. For interactive onboarding, leave browser opening enabled. For an older runtime, run `./watermark upgrade` with the same instance, context and alert configuration. It preserves the named volume and ports. A second checkout needs its own instance name and free ports.
3. Run `./watermark verify`. The success condition is a scheduler-created equipment_raw run, its triggered equipment_trusted and equipment_refined runs, their matching DuckDB stage receipts and the expected example rows. The image enables passwordless local admin access. Verification also opens a fresh session and reads all three DAGs through the Airflow API. If the UI asks for credentials, check the published ports and the image rebuild procedure in the setup guide. The [environment file map](../../../environment/README.md) identifies the startup and proof code. Inspect the lower-left Airflow pane and lower-right delivery trace if the proof fails.
4. Report the URL, measured result and the two shutdown choices. Keep the workspace running when the user requests live access. A sleep stops scheduling and releases the dedicated VM's memory.

For a development checkout, install the host Python and formatter tools using the [verification guide](../../../docs/verification.md), run `./scripts/install-git-hooks`, and use `./scripts/check-staged` to exercise the staged gate. Container-only demonstration users can start Watermark directly.

When changing setup, update the runtime manifest, launcher, setup guide and this procedure together as applicable. Run the onboarding tests and rehearse the setup from a new clone with isolated state. A new release upstream is a reason to review a pin and retest the stack.
