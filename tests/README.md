# tests

Run the [regression suite](../docs/verification.md#run-the-regression-suite) with `./scripts/check-coverage`. For a single behavior, try `.venv/bin/python -m unittest discover -s tests -p test_release_evidence.py -v`. The [browser checks](browser/README.md) use a running Console.

## Directory map

| Entry | Purpose |
|---|---|
| [browser/](browser/) | Browser-level checks for the running Watermark Console. |
| [product_fixture.py](product_fixture.py) | Build a canonical product workspace for tests with domain-specific contracts. |
| [test_acceptance_generic.py](test_acceptance_generic.py) | Verify candidate models against packet fixtures across supported source formats. |
| [test_airflow_reporter.cjs](test_airflow_reporter.cjs) | Checks selection events and their allowed browser origin. |
| [test_alerts.py](test_alerts.py) | Exercise incident delivery without contacting external destinations. |
| [test_architecture_rules.py](test_architecture_rules.py) | Exercise dependency directions for shared rules, adapters and product entry points. |
| [test_asset_style.py](test_asset_style.py) | Check the repository formatter against freshly generated pipeline metadata. |
| [test_blob_preview.py](test_blob_preview.py) | Bound the amount of SQLite blob data fetched for source previews. |
| [test_checks_directory.py](test_checks_directory.py) | Check the authoring layout produced by product registration. |
| [test_code_docs.py](test_code_docs.py) | Exercise documentation diagnostics against small, isolated Python sources. |
| [test_console_routes.py](test_console_routes.py) | Exercise Console HTTP routes and input handling. |
| [test_controller_generic.py](test_controller_generic.py) | Exercise the build controller with an isolated meter contract and worker. |
| [test_deadline_metadata.py](test_deadline_metadata.py) | Validate deadline and raw arrival settings through release capture. |
| [test_delimited.py](test_delimited.py) | Check CSV and TSV substitution, independent bytes, previews and watch metadata. |
| [test_delivery_timeline.py](test_delivery_timeline.py) | Timeline joins always use the selected delivery, execution and Airflow task identities. |
| [test_factory.py](test_factory.py) | Exercise factory creation and registration in isolated workspaces. |
| [test_feed_command.py](test_feed_command.py) | The operator command displays recorded capture evidence without polling the source. |
| [test_file_watch.py](test_file_watch.py) | Exercise the scheduled inbox with a controlled clock and real atomic renames. |
| [test_git_gate.py](test_git_gate.py) | Exercise Git's actual commit hook and index with an isolated test repository. |
| [test_incremental_feed.py](test_incremental_feed.py) | Outbox intervals are bound to raw commits, including interrupted pulls. |
| [test_incremental_schedule.py](test_incremental_schedule.py) | The scheduled product uses a live source only during its raw capture. |
| [test_layer_quality_rules.py](test_layer_quality_rules.py) | Quality rules see the proposed layer and its own delivery's predecessor. |
| [test_lineage.py](test_lineage.py) | Verify lineage origins, row controls, and unknown handling. |
| [test_metadata.py](test_metadata.py) | Exercise YAML authoring and file discovery at the pipeline metadata boundary. |
| [test_named_rejections.py](test_named_rejections.py) | Require named acceptance failures to match the approved stage and check. |
| [test_onboarding.py](test_onboarding.py) | Keep the agent and operator setup paths connected to the executable entry points. |
| [test_product_layout.py](test_product_layout.py) | Validate the generated layer definitions, approved bundle, and editable boundary. |
| [test_product_runtime.py](test_product_runtime.py) | Cross-process layer handoffs, immutable batches and transactional visibility. |
| [test_product_schedule.py](test_product_schedule.py) | Verified Airflow packages pin each downstream attempt to its original raw delivery. |
| [test_semantic.py](test_semantic.py) | Check semantic contracts, graph integrity and publication guards before committing. |
| [test_project.py](test_project.py) | Run the onboarding commands, rejection rule and release recovery through the CLI. |
| [test_project_authoring.py](test_project_authoring.py) | Protect edits, generated files and retries of worker builds. |
| [test_project_scheduler.py](test_project_scheduler.py) | Restore deployed project schedules from retained releases. |
| [test_publication_status.py](test_publication_status.py) | Database-backed status has the same meaning in the CLI and Watermark. |
| [test_quality_metadata.py](test_quality_metadata.py) | Verify layer-owned quality declarations and their archived SQL inputs. |
| [test_quality_release.py](test_quality_release.py) | Release packages retain exactly the quality specifications proved by the verifier. |
| [test_release_evidence.py](test_release_evidence.py) | Prevent stale report approvals, changed replay history and false deadline credits. |
| [test_report_readiness.py](test_report_readiness.py) | Verify source controls, read confirmation, deadlines and restricted access. |
| [test_repository_checks.py](test_repository_checks.py) | Verify repository and Git checks in temporary checkouts. |
| [test_repository_style.py](test_repository_style.py) | Verify repository diagnostics on the exact files selected for a style check. |
| [test_revision_acceptance.py](test_revision_acceptance.py) | Check the independent verifier's expected rows for corrected deliveries. |
| [test_revision_policy.py](test_revision_policy.py) | Exercise correction order and ties across committed delivery boundaries. |
| [test_runtime_generic.py](test_runtime_generic.py) | Run arbitrary product models against typed inputs and inspect published results. |
| [test_scheduled_release.py](test_scheduled_release.py) | A scheduled product runs only verified artifacts and the input pinned to the raw DAG. |
| [test_scheduled_selection.py](test_scheduled_selection.py) | A scheduled proof follows a single DAG run independent of viewer history. |
| [test_sla_monitor.py](test_sla_monitor.py) | Deadline and recovery evidence for scheduled deliveries independent of Airflow tasks. |
| [test_source_inspector.py](test_source_inspector.py) | Read-only source previews stay bounded and limited to explicit inputs. |
| [test_sqlite_style.py](test_sqlite_style.py) | Check canonical formatting against executable SQLite source definitions. |
| [test_standards.py](test_standards.py) | Challenge repository linters with malformed and misconfigured candidate sources. |
| [test_store_returns_product.py](test_store_returns_product.py) | Exercise the real store writer and the analyst-facing SQL together. |
| [test_viewer.py](test_viewer.py) | Check console inspection APIs against a minimal workspace and warehouse. |
| [test_workspace_cli.py](test_workspace_cli.py) | Check lower-level workspace command behavior. |
| [test_adoption.py](test_adoption.py) | Verify DuckDB discovery, adoption and snapshot isolation. |
| [test_bundle.py](test_bundle.py) | Check adoption refusals, model grain, metric dependencies, R2RML and inferred lineage. |
