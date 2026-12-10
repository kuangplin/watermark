# Local Airflow environment

The root Watermark launcher starts the container. Inside it, the startup script prepares the example, launches Watermark Console and starts Airflow. A scheduled run binds to the verified pipeline and input before ingestion.

| File | Responsibility |
|---|---|
| [versions.env](versions.env) | Pins the Airflow image and Mac runtime tools. The installer verifies the downloaded tool archives against the recorded hashes. |
| [Dockerfile](Dockerfile) | Builds a Python environment for the pipeline inside the pinned Airflow image. Configures the local Airflow admin session. |
| [Dockerfile.dockerignore](Dockerfile.dockerignore) | Filters a build from the checkout. The launcher separately stages just the Dockerfile and requirements in a temporary build directory. |
| [start.sh](start.sh) | Locates persistent data, prepares the demo, and supervises the console and Airflow processes. Its verify mode invokes the scheduled proof. |
| [prepare.py](prepare.py) | Registers the demo contract, fills missing files and promotes a verified release. Checks existing data before upgrading an older installation. |
| [dags/pipeline_delivery.py](dags/pipeline_delivery.py) | Declares the daily UTC DAG and its ingest task, including retry timing and the one-active-run limit. |
| [release.py](release.py) | Captures contract, models, DDL, checks, DAG source and input. Verifies them before activation and binds each Airflow run to one release for retries. |
| [airflow_state.py](airflow_state.py) | Reads Airflow metadata in read-only mode. Provides recent history to the console and follows a specific scheduled run for verification. |
| [check_schedule.py](check_schedule.py) | Implements the scheduled proof invoked by the launcher. Checks the Airflow session and task receipt, then compares the journal, DuckDB commit marker and published demo rows. |
| [airflow-theme.json](airflow-theme.json) | Supplies the native Airflow theme tokens. The startup script passes the JSON to Airflow. Watermark Console has its own stylesheet. |

The console implementation lives in [watermark_console](../watermark_console/server.py). Pipeline authors work in the selected workspace's contracts and layer folders.
