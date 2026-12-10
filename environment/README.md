# Local Airflow environment

Author each DAG alongside its product in `pipelines/<layer>/<product>/dag.py`. The environment directory holds shared infrastructure for running those DAGs. The root Watermark launcher starts the container. Inside it, the startup script prepares both examples, launches Watermark Console and starts Airflow. The daily equipment DAG pins the verified product and input. The hourly store returns DAG pins the verified release and freezes the next live outbox batch. The trusted and refined DAGs follow that delivery through explicit Airflow triggers.

## Directory map

| Entry | Purpose |
|---|---|
| [versions.env](versions.env) | Pins the Airflow image and Mac runtime tools. The installer verifies the downloaded tool archives against the recorded hashes. |
| [Dockerfile](Dockerfile) | Builds a Python environment for the pipeline inside the pinned Airflow image. Configures the local Airflow admin session. |
| [Dockerfile.dockerignore](Dockerfile.dockerignore) | Filters a build from the checkout. The launcher separately stages just the Dockerfile and requirements in a temporary build directory. |
| [start.sh](start.sh) | Locates persistent data, installs the worked examples, and supervises the console, independent SLA monitor, and Airflow processes. Its verify mode accepts `equipment` or `store_returns`. |
| [plugins/](plugins/) | [Plugin registration](plugins/watermark_ui.py) and the [browser reporter](plugins/reporter.js) register an Airflow base-layout plugin that reports the DAG and run selected in the embedded native UI to the configured loopback Console origin. |
| [airflow-theme.json](airflow-theme.json) | Supplies the native Airflow theme tokens. The startup script passes the JSON to Airflow. Watermark Console has its own stylesheet. |

The embedded Airflow page uses the console’s dark palette even when the browser prefers light mode.

The console implementation lives in [watermark_console](../watermark_console/server.py). Pipeline authors work in the selected workspace's contracts and layer folders.

Equipment [setup](../demo/equipment/setup.py) and the [scheduled proof](../demo/equipment/check_schedule.py) live alongside the demo data.

Shared layer execution, release binding, DAG construction and run lookup live in [pipelines/common](../pipelines/common).
