# Local Airflow environment

Author each DAG alongside its product in `pipelines/<layer>/<product>/dag.py`. The environment directory holds shared infrastructure for running those DAGs. The root Watermark launcher starts the container. Inside it, the startup script prepares the example, launches Watermark Console and starts Airflow. The daily raw DAG pins the verified product and input. The trusted and refined DAGs follow that delivery through explicit Airflow triggers.

| File | Responsibility |
|---|---|
| [versions.env](versions.env) | Pins the Airflow image and Mac runtime tools. The installer verifies the downloaded tool archives against the recorded hashes. |
| [Dockerfile](Dockerfile) | Builds a Python environment for the pipeline inside the pinned Airflow image. Configures the local Airflow admin session. |
| [Dockerfile.dockerignore](Dockerfile.dockerignore) | Filters a build from the checkout. The launcher separately stages just the Dockerfile and requirements in a temporary build directory. |
| [start.sh](start.sh) | Locates persistent data, prepares the demo, and supervises the console and Airflow processes. Its verify mode invokes the scheduled proof. |
| [prepare.py](prepare.py) | Seeds the demo, restores DAG files from verified releases on restart, and preserves pre-existing volume data on upgrade. |
| [product_dags.py](product_dags.py) | Builds the three Airflow DAGs from the verified layer entry points. Each stage runs in the factory interpreter, with independent retries. Raw and trusted trigger their immediate successors after success. |
| [legacy_delivery.py](legacy_delivery.py) | Deprecated single-DAG definition for historical task retries on upgraded volumes. Fresh installations omit it. |
| [release.py](release.py) | Captures contract, models, DDL, checks, DAG source and input. Verifies them before activation and binds each Airflow run to one release for retries. |
| [airflow_state.py](airflow_state.py) | Reads Airflow metadata in read-only mode. Provides recent history to the console and follows a specific scheduled run for verification. |
| [check_schedule.py](check_schedule.py) | Implements the scheduled proof invoked by the launcher. Checks the Airflow session and task receipt, then compares the journal, DuckDB commit marker and published demo rows. |
| [plugins/watermark_ui.py](plugins/watermark_ui.py), [plugins/reporter.js](plugins/reporter.js) | Register an Airflow base-layout plugin that reports the DAG and run selected in the embedded native UI to the configured loopback Console origin. |
| [airflow-theme.json](airflow-theme.json) | Supplies the native Airflow theme tokens. The startup script passes the JSON to Airflow. Watermark Console has its own stylesheet. |

The console implementation lives in [watermark_console](../watermark_console/server.py). Pipeline authors work in the selected workspace's contracts and layer folders.
