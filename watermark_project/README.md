# Project commands

Start with the [operator walkthrough](../docs/projects.md). Follow the command from the argument parser into one service. All delivery paths converge on the [shared runtime](../pipelines/common/product_runtime.py).

## Directory map

| Entry | Purpose |
|---|---|
| [__init__.py](__init__.py) | Package boundary for project commands. |
| [__main__.py](__main__.py) | Parse commands, find the project and serialize changes. |
| [project.py](project.py) | Scaffold, compile and verify one author folder. |
| [operations.py](operations.py) | Check promotion policy, select releases and run deliveries. |
| [replay.py](replay.py) | Rebuild a generation range without advancing live cursors. |
| [scheduler.py](scheduler.py) | Restore only the selected environment when Airflow starts. |
| [semantic.py](semantic.py) | Compile, validate and query local semantic products. |
| [registry.py](registry.py) | Persist graph revisions, inferred dependencies and semantic activation history. |
| [adoption.py](adoption.py) | Scaffold immutable synthetic products from DuckDB schemas. |
| [bundle.py](bundle.py) | Validate bounded SQL models, compile metric dependencies and execute approved groups. |
| [knowledge.py](knowledge.py) | Generate RDF, SHACL and R2RML from reviewed keys, releases and metrics. |
