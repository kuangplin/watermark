# Start Watermark locally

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

The launcher initializes a worked equipment workspace inside a named Docker volume and verifies the example SQL against its contract. The checkout's default pipeline registry stays empty. The verified model files, contract, and sample input are retained in the content-addressed release catalog in the named volume. An enabled daily DAG at midnight UTC binds each run to the verified contract, SQL, and input on its first ingestion attempt. Retries use that same release. Edits to the authoring workspace take effect only through a subsequent verified release. On first start, Airflow schedules the most recent completed daily interval. Re-running the example grows the raw history and preserves the published result.

The [environment file map](../environment/README.md) traces the Docker build, Airflow startup and scheduled verification.

## What opens

The launcher waits for the viewer and Airflow HTTP endpoints before opening Watermark in your default browser. Headless sessions can use `WATERMARK_OPEN=0 ./watermark up`. The default viewer port is 58175 and the Airflow port is 8080. Both published ports bind to loopback. The four panes show the repository and generated SQL, DuckDB tables, Airflow run history and the native Airflow UI, and delivery or build logs. Drag the divider beside Project files to resize the tree, or focus the divider and use the arrow keys. Hide files and Show files toggle the tree while preserving its width. The DuckDB table picker stays open during automatic refreshes. Choose a table to load its rows or press Escape to dismiss the picker.

The Work plan button opens a movable panel over the workspace. Each task has a [local work plan](PLAN.md) that refreshes while the viewer is open. The default view follows the sole active task across handoffs. With multiple tasks, choose a plan by name to pin it. When viewer code changes, the open tab picks up the new interface automatically. A fresh clone has no active plan. Drag the title or focus it and use the arrow keys. Minimize hides the panel and remembers its position.

Watermark Console waits for the Airflow web service before loading its embedded UI and retries while the service starts. The bottom-left pane opens the native Airflow run list. Airflow loads the [Watermark palette and typography](../environment/airflow-theme.json) through its native theme configuration when Watermark starts. Navigate runs and tasks directly in the pane. Expand gives the selected page the full workspace. Restore panes returns to the four-pane layout. The optional Run history view provides a compact summary and links to task logs. The Watermark image opens the native UI with admin access and no sign-in. Anyone who can reach the Airflow port has that access. Use the launcher's loopback bindings for this single-user environment. Existing containers keep the configuration of the image that created them. To adopt the new default, follow the image rebuild procedure below and retain the named volume.

`./watermark verify` selects the newest scheduler-created DAG run, follows that run ID through completion, then checks its ingest task, delivery journal event, and DuckDB transaction marker. A newer manual run does not affect the selection. A failed selected run fails verification. It independently queries the published table for north (two readings, peak 12) and south (one, peak −1). It exits nonzero on failed evidence. This command verifies the sample with its fixed expected output.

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
| Changed image or factory dependency pins | Stop the named container, remove that stopped container while retaining its named volume, and run the launcher to rebuild. For a migration to a different Airflow metadata schema, use a fresh instance or back up and migrate the volume first. |

The checkout is bind-mounted read-only. The named volume contains scheduler metadata, input snapshot, SQL, target DuckDB, delivery journal and task logs. Removing the container preserves it. Removing the volume or deleting the Colima VM removes local state. The viewer and standalone Airflow run while Watermark is running. Onboarding routes for agents are in the [setup skill](../.agents/skills/watermark-setup/SKILL.md).
