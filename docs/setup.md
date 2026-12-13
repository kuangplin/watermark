# Start Watermark locally

## Complete local setup

Clone the repository once, then run one command in its root.

```sh
git clone https://github.com/kuangplin/watermark.git
cd watermark
./watermark setup
```

| Command | Expected result |
|---|---|
| `./watermark setup sample` | Build the UI, run 76 questions and serve the lab. A fresh clone uses captured graph and publication evidence. An existing live project stays live. |
| `./watermark setup lab` | Also provision the framework, Java, DuckDB JDBC, Ontop and two local MCP servers for stdio clients. Publish the retail examples, run a real virtual graph query, check both MCP interfaces and report the UI URL. |
| `./watermark setup` | Run the live lab path, then start the independent Docker demonstration and verify equipment and store returns in Airflow. The scheduler demo runs its own two products. |

Use Bash, Git, curl, OpenSSL and tar on macOS or glibc Linux (arm64 or x86_64). First setup needs internet, several minutes and space for the tool archives, virtual environments and Docker image. Install a local Docker Engine for full setup on Linux or Intel Mac. On Apple Silicon the installer can provision missing Docker tools under your home directory. Use a trusted local Unix socket. No cloud credentials or model key are required. The graph and web application use synthetic records and loopback only.

The [bootstrap](../scripts/setup) verifies archive SHA-256 values from [the lab pins](../graph-lab/runtime.env), installs uv and Node under `.setup/`, and uses uv to provision Python 3.12 when needed. Python environments live in `.venv`, `graph-lab/.venv` and `graph-lab/Watermark-Lab/.agent`. Java and Ontop stay under `graph-lab/Watermark-Lab/runtime`. Keep the checkout at a stable path. Existing compatible environments are reused and dependencies refreshed. The command can recreate node_modules. No shell profile or global agent settings are changed.

### How an agent verifies completion

1. Check for the final verified message and a successful exit. The live lab expects 28 Meridian releases, 39 metrics, 10 matching graph rows, and 76 benchmark cases including 14 expected refusals. The Department example publishes nine products, the smaller retail project three, and the returns tutorial one.
2. Open [Graph Lab](http://127.0.0.1:8765/#meridian) and [trace L5](../graph-lab/README.md#start-with-meridian). The HTTP probe checks the active mode and metric catalog. Recheck with `cd graph-lab && .venv/bin/python -m meridian doctor` in a separate shell. If your agent stops child processes, restart with `cd graph-lab && .venv/bin/python server.py`.
3. For an agent with stdio support, supply the absolute path printed for `graph-lab/meridian/mcp.sh` as the server command, no arguments. The separate returns tutorial uses `graph-lab/Watermark-Lab/agent.sh`. The tests start real clients and servers. Registration in a particular agent is optional and client-specific.
4. In full mode verify the two scheduler receipts and report [Console](http://127.0.0.1:58175) and [Airflow](http://127.0.0.1:8080). The HTTP interfaces are local development services with no user authentication. Keep them private.

### Recovery and stopping

Rerun the same command after fixing the reported stage. A failed receipt or an edited product requires investigation with `watermark status NAME` from its project. Preserve existing publications, hooks and Docker volumes. If Docker fails after the lab starts, report the lab URL and the scheduler blocker separately. Use `GRAPH_LAB_PORT=8766 ./watermark setup lab` when another app owns 8765. For another Docker checkout choose an independent instance and ports as described below. If the launcher reports an older image, setup leaves it in place and checks both scheduled deliveries. Report this as reuse of the previous runtime. Use `./watermark upgrade` only for an intentional upgrade of an existing runtime.

Server logs and its PID are under `.setup/server-PORT.log` and `.setup/server-PORT.pid`. To stop Graph Lab, check the printed PID with `ps -p PID -o command=` and run `kill PID` only for this checkout's server.py. Use `./watermark stop` for the demo container or `./watermark sleep` to release its dedicated VM. Live setup installs [repository hooks](../scripts/install-git-hooks) when no custom hooks conflict. For manual development checks, use `export PATH="$PWD/.setup/bin:$PWD:$PATH"` from the repository root.

For a pipeline project, follow the [host setup](operations.md#1-set-up-a-clean-checkout) and [project commands](projects.md). These commands work without Docker through local delivery. To schedule a deployed project, first build the runtime image with `./watermark up` from this checkout. Then run `watermark serve` from the project. It uses the existing local image, starts a separate foreground container and binds Console and Airflow to loopback ports 58176 and 8081. Override them with `WATERMARK_PORT` and `WATERMARK_AIRFLOW_PORT`. Use the same Docker context and instance as the image build.

The container mounts the chosen environment at its original absolute path. Keep the directory private and use only a trusted local Docker host. The Airflow UI grants local admin access. Ctrl-C stops the project service. Releases, reports and checkpoints remain on disk. Airflow's own container metadata is ephemeral. Restart after deploying to refresh the source browser. The remaining instructions manage the independent demo instance.

From a clone of this repository, change into the checkout root. The container path needs Git and a local Linux Docker Engine. On Apple Silicon macOS, the included installer supplies the Docker client, Colima and Lima under your account. It checks the three published artifacts against pinned SHA-256 values. Hardware virtualization, internet access for the initial downloads and two free loopback ports are required. The [version manifest](../environment/versions.env) selects the tested tool versions and Airflow image, including Python inside the container. The [factory package pins](../requirements.txt) apply inside an isolated virtual environment. The host needs neither Python nor a coding-agent account to run the demonstration.

## First start

On Apple Silicon with no container tools:

```sh
./scripts/install-runtime
./watermark up
./watermark verify
```

With an existing local Docker Engine on Linux, start at `./watermark up`. On an Intel Mac, install Docker CLI and a compatible local engine independently. Select an existing local context explicitly with `DOCKER_CONTEXT` to reuse it. The launcher finds the user-scoped tools without changes to shell startup files. To use the Docker CLI directly after the installer, put `$HOME/.local/bin` on your shell path. The native installer is tested on Apple Silicon.

On macOS, startup creates or resumes a dedicated Colima VM with 2 CPUs, 4 GiB RAM, a 20 GiB virtual disk and Kubernetes disabled. One Airflow standalone container runs the scheduler, DAG processor, triggerer, API/UI and Watermark viewer. Airflow uses its own SQLite metadata store. Pipeline events have a separate SQLite journal, and analyst-facing tables live in DuckDB. This is a local, single-user development setup.

The launcher installs equipment and store returns into one workspace in a named Docker volume. Each product passes its independent verifier before promotion. `equipment_raw` runs at midnight Eastern time. On its first task attempt, it records an immutable assignment to one verified release, including the input. Its successful raw task triggers `equipment_trusted`, which in turn triggers `equipment_refined`. Each downstream DAG receives the same raw run, delivery ID and release ID. Clearing a task reuses that binding. Each stage can retry independently. Airflow discovers factory-generated entry points installed from the verified catalog. Authoring edits take effect after a new package passes verification. The scheduler runs the latest completed daily interval on first start.

The service stores the active authoring workspace in `$WATERMARK_DATA/products/workspace` and the analytical database in `$WATERMARK_DATA/products/warehouse.duckdb`. The event journal sits beside the database. The release catalog and generated Airflow DAGs live one directory higher. If an existing installation keeps a current three-layer workspace directly under the data root, stop the service and back up the volume before relocating that workspace, warehouse, and companion journal into an empty `products/` directory. An installation already using `products/` is ready as-is.


Startup restores the DAGs for both verified releases. The hourly `store_returns_raw` DAG reads the SQLite outbox at `$WATERMARK_DATA/sources/store_returns.sqlite`. Each raw run freezes its batch under its delivery ID. An edit committed after capture appears in a later poll. Trusted and refined follow the original raw delivery. Restarting preserves the source, cursor, and verified releases. To install store returns in an already-running checkout, run `./watermark stop`, then `WATERMARK_OPEN=0 ./watermark up`.

The [environment file map](../environment/README.md) traces the Docker build, Airflow startup and scheduled verification.

## What opens

The launcher waits for the viewer and Airflow HTTP endpoints before opening Watermark in your default browser. Headless sessions can use `WATERMARK_OPEN=0 ./watermark up`. The default viewer port is 58175 and the Airflow port is 8080. Both published ports bind to loopback. The four panes show the repository and generated SQL, DuckDB tables, Airflow run history and the native Airflow UI, and delivery or build logs. Drag the divider beside Project files to resize the tree, or focus the divider and use the arrow keys. Hide files and Show files toggle the tree while preserving its width. The DuckDB table picker stays open during automatic refreshes. Choose a table to load its rows or press Escape to dismiss the picker.

The Work plan button opens a movable panel over the workspace. Each task has a [local work plan](PLAN.md) that refreshes while the viewer is open. The default view follows the sole active task across handoffs. With multiple tasks, choose a plan by name to pin it. When viewer code changes, the open tab picks up the new interface automatically. A fresh clone has no active plan. Drag the title or focus it and use the arrow keys. Minimize hides the panel and remembers its position.

Watermark Console waits for the Airflow web service before loading its embedded UI and retries while the service starts. The bottom-left pane opens the native Airflow DAG list. Airflow loads the [Watermark palette and typography](../environment/airflow-theme.json) through its native theme configuration when Watermark starts. Navigate runs and tasks directly in the pane. Selecting a native DAG run pins its warehouse delivery in the console. Task-log links include the Airflow attempt number. The Airflow base-layout plugin reports only the DAG ID and run ID to the parent on the configured loopback console port. Expand gives the selected page the full workspace. Restore panes returns to the four-pane layout. The optional Run history view provides a compact summary and links to task logs. The Watermark image opens the native UI with admin access and no sign-in. Anyone who can reach the Airflow port has that access. Use the launcher's loopback bindings for this single-user environment. Existing containers keep the configuration of the image that created them. To adopt the new default, run the volume-preserving upgrade below.

`./watermark verify` selects the newest scheduler-created `equipment_raw` run, waits for that run and its two exact triggered runs, and checks each stage task. It validates the three warehouse receipts for the pinned delivery and release, its terminal journal event and DuckDB publication marker. It also queries `refined_equipment` for north (two readings, peak 12) and south (one, peak −1). A failed selected run or mismatched result fails the command.

Run `./watermark verify store_returns` to follow the newest scheduled returns run through all three DAGs. It checks the release and stage receipts, acknowledged cursor range, captured row count, and publication marker, then prints the current store/product totals. For packages with independent source totals it also validates the [restricted reader](../demo/store_returns/README.md#try-the-restricted-reader) against the same run. A legacy release has no such confirmation.

## Operate and troubleshoot

| Command or condition | Behavior |
|---|---|
| `./watermark status` | Show the selected container, host port mappings and a current container memory sample. VM allocation and container working set are different measurements. |
| `./watermark logs` | Show recent container startup and scheduling messages. For a failed task open its Airflow log and compare the delivery trace. |
| `./watermark stop` | Stop the container with its volume retained. |
| `./watermark sleep` | Stop the container and the dedicated Colima VM. The scheduler resumes on the next start with catchup disabled. |
| Ports already used | Before first launch set `WATERMARK_PORT` and `WATERMARK_AIRFLOW_PORT` to free local ports. For a second checkout also set a different `WATERMARK_INSTANCE` and use it for all commands. |
| No connection to Docker | Check that the CLI is installed and its selected local context is reachable. On the Mac the launcher can start its own Colima profile. |
| Empty tables at first load | A healthy HTTP server can precede the first scheduled run. Run the proof command and inspect the Airflow pane. |
| Changed model or input fixture | A changed example must pass independent verification before promotion. Bound runs retain their original release. A legacy volume with an input inconsistent with its recorded hash requires investigation or a separately named instance. |
| Changed image or factory dependency pins | Run `./watermark upgrade` with the same instance and Docker context. The launcher fingerprints the pinned Airflow/Python image, Dockerfile and Python requirements. A missing fingerprint on an older container also requires this one-time upgrade. |

Upgrade rebuilds the image before stopping the service. It retains the old container under the printed name, reattaches its named volume at `/opt/airflow`, and reuses its ports and configured data directory. Supply any deployment-specific alert environment variables again when upgrading. Run `./watermark verify` after startup. Repeating upgrade on an already-current container starts the same container. A stopped previous container shares the active volume. Keep it stopped. For a change to the Airflow metadata schema, back up the volume and follow the Airflow migration procedure before upgrading.

The checkout is bind-mounted read-only. The named volume contains scheduler metadata, input snapshot, SQL, target DuckDB, delivery journal and task logs. Removing the container preserves it. Removing the volume or deleting the Colima VM removes local state. The viewer and standalone Airflow run while Watermark is running. Onboarding routes for agents are in the [setup skill](../.agents/skills/watermark-setup/SKILL.md).

<!-- watermark:interface:start -->
## Launcher environment defaults

| Variable | Default |
|---|---|
| `WATERMARK_AIRFLOW_PORT` | `8080` |
| `WATERMARK_INSTANCE` | `watermark` |
| `WATERMARK_PORT` | `58175` |
<!-- watermark:interface:end -->
