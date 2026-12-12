"""Protect repository checks that read the Git index and format multiple languages."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from harness import asset_style, repository_style
from scripts import git_gate


ROOT = Path(__file__).resolve().parents[1]


class RepositoryCheckTests(unittest.TestCase):
    """Use a disposable repository and real local tools, without modifying the checkout."""

    def setUp(self):
        """Keep the active Git index and checkout separate from the fixture."""
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(self.root)
        clean = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        clean.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        environment = patch.dict(os.environ, clean, clear=True)
        environment.start()
        self.addCleanup(environment.stop)
        subprocess.run(["git", "init", "-q"], check=True)

    def install_formatter(self):
        """Use the real asset launcher, resolved from the fixture checkout."""
        for rel in ("scripts/format-assets", "harness/asset_style.py", "harness/metadata.py"):
            target = Path(rel)
            target.parent.mkdir(exist_ok=True)
            shutil.copy(ROOT / rel, target)

    def test_hook_executes_the_staged_script_and_propagates_its_status(self):
        """Never trust an unstaged edit of the checker to authorize a commit."""
        self.assertEqual(git_gate.main(), 0)
        script = Path("scripts/git_gate.py")
        script.parent.mkdir()
        script.write_text("import sys\nsys.exit(7 if sys.argv[1] == '--snapshot' else 2)\n")
        subprocess.run(["git", "add", str(script)], check=True)
        script.write_text("raise SystemExit(0)\n")
        self.assertEqual(git_gate.main(), 7)

    def test_index_export_preserves_staged_bytes_modes_and_local_links(self):
        """Changing an executable on disk cannot affect the staged snapshot."""
        entry = Path("run job")
        entry.write_bytes(b"#!/bin/sh\necho approved\n")
        entry.chmod(0o755)
        Path("shortcut").symlink_to(entry)
        manifest = Path("pipelines/manifests/sales.yaml")
        manifest.parent.mkdir(parents=True)
        manifest.write_text("version: 2\n")
        subprocess.run(["git", "add", "."], check=True)
        entry.write_text("working changes")
        snapshot = self.root / "snapshot"
        products = git_gate.export_index(snapshot)
        self.assertEqual(products, {(Path("."), "sales")})
        self.assertTrue((snapshot / "shortcut").is_symlink())
        self.assertTrue(os.access(snapshot / entry, os.X_OK))
        self.assertEqual((snapshot / "shortcut").read_bytes(), b"#!/bin/sh\necho approved\n")
        Path("escape").symlink_to("../outside")
        subprocess.run(["git", "add", "escape"], check=True)
        with self.assertRaisesRegex(ValueError, "outside snapshot"):
            git_gate.export_index(self.root / "second")

    def test_product_selection_tracks_shared_and_workspace_changes(self):
        """A shared rule rechecks all products while a demo helper stays local."""
        demo = (Path("demo/retail"), "returns")
        products = {demo, (Path("."), "sales")}
        for path, expected in (
            ("demo/retail/setup.py", {demo}),
            ("demo/retail/contracts/returns/contract.yaml", {demo}),
            ("demo/retail/pipelines/raw/returns/checks.sql", {demo}),
            ("pipelines/manifests/sales.yaml", {(Path("."), "sales")}),
            ("harness/contracts.py", products),
            ("docs/setup.md", set()),
            ("contracts/deleted/contract.yaml", set()),
        ):
            with self.subTest(path=path):
                self.assertEqual(git_gate.selected_products(products, [Path(path)]), expected)

    def test_snapshot_and_worktree_report_the_same_missing_map(self):
        """Require linked documentation in both the editable tree and the exported snapshot."""
        self.install_formatter()
        Path(".git/info/exclude").write_text("scripts/\nharness/\nsnapshot-*/\n")
        readme = Path("README.md")
        readme.write_text("## Directory map\n")
        for expected in (0, 1):
            if expected:
                Path("guide.md").write_text("A new guide.\n")
            with (
                patch.object(repository_style, "__file__", str(self.root / "harness/repository_style.py")),
                patch.object(sys, "argv", ["format-code"]),
                redirect_stdout(StringIO()) as working,
            ):
                result = repository_style.main()
            self.assertEqual(result, expected)
            snapshot = self.root / f"snapshot-{expected}"
            subprocess.run(["git", "add", "."], check=True)
            git_gate.export_index(snapshot)
            with patch.object(sys, "path", sys.path.copy()), redirect_stdout(StringIO()) as staged:
                result = git_gate.check_snapshot(snapshot, [], [], ROOT)
            self.assertEqual(result, expected)
            self.assertEqual(
                json.loads(working.getvalue())["diagnostics"], json.loads(staged.getvalue())["diagnostics"]
            )

    def test_asset_check_and_fix_preserve_generated_and_vendor_bytes(self):
        """Fix line endings, shell and web layout while skipping generated YAML and links."""
        originals = {
            Path("Dockerfile"): b"FROM scratch\r\n\r\n",
            Path("launch"): b"#!/bin/sh\nif true;then echo ready;fi\n",
            Path("app.js"): b"const name='sensor'",
            Path("settings.yaml"): b"options: &defaults {enabled: true}\nuse: *defaults\n",
            Path("generated.yaml"): b"values:\n- a\n- b\n",
            Path("watermark_console/assets/mermaid/vendor.js"): b"const vendor='pinned'",
        }
        for path, content in originals.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        link = Path("linked.js")
        link.symlink_to("app.js")
        paths = [*originals, link, Path("gone.sh")]
        with redirect_stderr(StringIO()) as errors:
            self.assertTrue(asset_style.format_files(paths, False, ROOT))
        self.assertIn("expected LF", errors.getvalue())
        self.assertEqual({p: p.read_bytes() for p in originals}, originals)
        self.assertFalse(asset_style.format_files(paths, True, ROOT))
        self.assertFalse(asset_style.format_files(paths, False, ROOT))
        self.assertEqual(Path("Dockerfile").read_bytes(), b"FROM scratch\n")
        self.assertNotEqual(Path("launch").read_bytes(), originals[Path("launch")])
        self.assertTrue(link.is_symlink())
        for path in (Path("generated.yaml"), Path("watermark_console/assets/mermaid/vendor.js")):
            self.assertEqual(path.read_bytes(), originals[path])

    def test_missing_formatter_is_actionable(self):
        """A checkout without web dependencies must fail rather than skip JavaScript."""
        Path("app.js").write_text("broken")
        with (
            patch.dict(os.environ, WATERMARK_FORMAT_TOOLS=str(self.root)),
            patch.object(sys, "argv", ["format-assets", "app.js"]),
            redirect_stderr(StringIO()) as errors,
        ):
            self.assertTrue(asset_style.main())
        self.assertIn("npm ci", errors.getvalue())

    def test_sql_dialects_share_check_and_write_modes(self):
        """Check both source and warehouse SQL, then fix layout without losing documentation."""
        self.install_formatter()
        paths = [Path("source.sql"), Path("transform.sql")]
        for path in paths:
            path.write_text("-- Count incoming events.\nselect    count(*) as total from events;\n")
        issues = repository_style.check_files(self.root, paths, tool_root=ROOT)
        self.assertEqual({item["path"] for item in issues}, set(map(str, paths)))
        self.assertFalse(repository_style.check_files(self.root, paths, write=True, tool_root=ROOT))
        self.assertFalse(repository_style.check_files(self.root, paths, tool_root=ROOT))
