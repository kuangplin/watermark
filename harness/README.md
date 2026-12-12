# harness

Contract validation, static checks, acceptance scenarios and run evidence.

[Follow one equipment reading](../docs/walkthrough.md) through the Python calls, SQL tables and logs.

## Directory map

| Entry | Purpose |
|---|---|
| [fixtures.py](fixtures.py) | Write input files for the verifier without using the production reader. |
| [__init__.py](__init__.py) | Validate pipeline contracts and verify delivery outcomes against approved examples. |
| [acceptance.py](acceptance.py) | Independent acceptance using the owner's examples and disposable local sources. |
| [architecture_rules.py](architecture_rules.py) | Enforce static dependency directions for Watermark's authored Python modules. |
| [asset_style.py](asset_style.py) | Format web assets, configuration, and shell entry points from the selected file tree. |
| [code_docs.py](code_docs.py) | Inspect Python documentation without importing or executing the source. |
| [contracts.py](contracts.py) | Approved pipeline contracts and their versioned SQL module paths. |
| [lineage.py](lineage.py) | Generate revision-bound column value and row-control lineage without SQL or data literals. |
| [metadata.py](metadata.py) | Read declarative pipeline metadata without constructing Python objects or expanding aliases. |
| [pipeline.py](pipeline.py) | Run raw, trusted and refined in order for ingestion and acceptance tests. |
| [repository_style.py](repository_style.py) | Check and format authored repository files using the same paths in Git and the working tree. |
| [sqlite_style.py](sqlite_style.py) | Format source schemas with the SQLite dialect, including STRICT tables and triggers. |
| [standards.py](standards.py) | Run the pinned local linters and return stable, source-relative diagnostics. |
| [telemetry.py](telemetry.py) | Local pipeline telemetry, independent of Codex and of the data transaction. |
| [readme_maps.py](readme_maps.py) | Checks directory maps against the files in the selected snapshot. |
| [documentation_impact.py](documentation_impact.py) | Checks operator reference sections against public interface declarations. |
