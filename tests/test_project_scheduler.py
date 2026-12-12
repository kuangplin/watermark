"""Recover project scheduling from verified releases without author files or demos."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from pipelines.common import release
from watermark_project import operations, project
from watermark_project.scheduler import restore_project


class ProjectSchedulerTests(unittest.TestCase):
    """Exercise the same local catalog that a project scheduler sees on startup."""

    def setUp(self) -> None:
        """Isolate each project and its generated Airflow files."""
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root, self.limit = project.discover(Path(temp.name).resolve(), "init")
        self.data = self.root / ".watermark/local"
        self.dags = self.data / "airflow-dags"
        self.workspace, self.warehouse = release.product_paths(self.data)

    def deploy(self, name: str) -> dict[str, str]:
        """Deploy a real project pipeline and keep the exact files approved for it."""
        project.scaffold(self.root, name, "equipment")
        package = operations.candidate(project.compile_plan(self.root, name), self.limit)
        operations.deploy(self.data, name, package, self.limit)
        return json.loads(package[0])["files"]

    def test_empty_project_requires_a_deployment(self) -> None:
        """Never bootstrap a demo in an empty project."""
        with self.assertRaisesRegex(ValueError, "Deploy a pipeline"):
            restore_project(self.data)
        self.assertFalse(self.data.exists())

    def test_restart_restores_only_active_pipelines(self) -> None:
        """Rebuild missing and stale DAGs and browser files from two verified packages."""
        expected_files = {}
        expected_dags = {}
        for name in ("ovens", "freezers"):
            files = self.deploy(name)
            expected_files.update(files)
            for stage in ("raw", "trusted", "refined"):
                expected_dags[f"{name}_{stage}.py"] = files[f"pipelines/{stage}/{name}/dag.py"]

        (self.root / "pipelines").rename(self.root / "offline")
        (self.root / ".watermark/build").rename(self.root / "offline_build")
        (self.dags / "ovens_raw.py").unlink()
        (self.dags / "freezers_refined.py").write_text("stale")
        (self.dags / "equipment_raw.py").touch()
        restore_project(self.data)

        self.assertEqual({p.name: p.read_text() for p in self.dags.glob("*.py")}, expected_dags)
        restored = {str(p.relative_to(self.workspace)): p.read_text() for p in self.workspace.rglob("*") if p.is_file()}
        self.assertEqual(restored, expected_files)
        self.assertFalse(self.warehouse.exists())

    def test_tampered_package_blocks_recovery(self) -> None:
        """Reject a changed manifest before reinstalling any missing files."""
        self.deploy("ovens")
        raw = self.dags / "ovens_raw.py"
        raw.unlink()
        with closing(sqlite3.connect(self.data / release.CATALOG)) as db, db:
            db.execute("DROP TRIGGER releases_immutable")
            db.execute("UPDATE releases SET manifest=?", (b"{}",))
        with self.assertRaisesRegex(ValueError, "verification receipt"):
            restore_project(self.data)
        self.assertFalse(raw.exists())
        self.assertFalse(self.workspace.exists())
