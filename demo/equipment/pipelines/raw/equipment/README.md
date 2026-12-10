# equipment · raw

Capture a delivery and validate its source rows before handing it to trusted.

<!-- watermark:file-map -->
## File map

| File | Purpose |
|---|---|
| [checks/.gitkeep](checks/.gitkeep) | Keeps the optional checks directory in a fresh checkout. |
| [checks.sql](checks.sql) | Find rows missing required source fields. |
| [dag.py](dag.py) | Airflow entry point for this layer's scheduled or upstream-triggered task. |
| [ddl.sql](ddl.sql) | Create raw_equipment with the column types and nullability approved for this layer. |
| [layer.yaml](layer.yaml) | Layer configuration, including its input, output, schema and named quality checks. |
| [transform.sql](transform.sql) | Copy approved source fields into raw_equipment in contract order. |

<!-- /watermark:file-map -->
