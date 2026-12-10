# equipment · trusted

Resolve source records to the product's agreed identity before handing them to refined. Output key: `reading_id`.

<!-- watermark:file-map -->
## File map

| File | Purpose |
|---|---|
| [checks/.gitkeep](checks/.gitkeep) | Keeps the optional checks directory in a fresh checkout. |
| [checks.sql](checks.sql) | Find rows with missing required fields or duplicate keys. |
| [dag.py](dag.py) | Airflow entry point for this layer's scheduled or upstream-triggered task. |
| [ddl.sql](ddl.sql) | Create trusted_equipment with the column types and nullability approved for this layer. |
| [layer.yaml](layer.yaml) | Layer configuration, including its input, output, schema and named quality checks. |
| [transform.sql](transform.sql) | Collapse repeated observations of the same equipment reading. |

<!-- /watermark:file-map -->
