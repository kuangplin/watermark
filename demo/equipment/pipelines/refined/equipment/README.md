# equipment · refined

Produce the analyst-facing result from the checked trusted snapshot. Output key: `site`.

<!-- watermark:file-map -->
## File map

| File | Purpose |
|---|---|
| [checks/positive_reading_count.sql](checks/positive_reading_count.sql) | Flag sites with no readings in the published summary. |
| [checks.sql](checks.sql) | Find rows with missing required fields or duplicate keys. |
| [dag.py](dag.py) | Airflow entry point for this layer's scheduled or upstream-triggered task. |
| [ddl.sql](ddl.sql) | Create refined_equipment with the column types and nullability approved for this layer. |
| [layer.yaml](layer.yaml) | Layer configuration, including its input, output, schema and named quality checks. |
| [transform.sql](transform.sql) | Publish the number of distinct readings and peak temperature for each site. |

<!-- /watermark:file-map -->
