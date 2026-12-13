"""Exercise Git's actual commit hook and index with an isolated test repository."""

import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

APP = Path(__file__).resolve().parents[1]


class GitGateTests(unittest.TestCase):
    """Compare hook behavior against the staged index and working-tree changes."""

    def setUp(self) -> None:
        """Initialize a temporary repository with the real hook and controlled gates."""
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "repo"
        self.root.mkdir()
        for rel in ["scripts", ".githooks"]:
            shutil.copytree(APP / rel, self.root / rel, ignore=shutil.ignore_patterns("__pycache__"))
        # A small harness makes scope and index inputs observable independently
        # of product SQLFluff tests; even its implementation must come from Git.
        self.write(
            "harness/standards.py",
            """
def python_check(root):
    return []
def product_check(root, name):
    path = root / 'contracts' / name / 'contract.yaml'
    return [] if path.is_file() and path.read_text() == 'ok' else [{'path': str(path)}]
""",
        )
        self.write(
            "harness/repository_style.py",
            "def check_files(root, paths, **kwargs): return []\ndef type_check(root, paths): return []\n",
        )
        shutil.copy(APP / "harness/documentation_impact.py", self.root / "harness/documentation_impact.py")
        self.write("harness/readme_maps.py", "def check_maps(root, paths): return []")
        self.write("contracts/root/contract.yaml", "ok")
        self.write("demo/example/contracts/demo/contract.yaml", "ok")
        self.write("demo/example/pipelines/trusted/demo/transform.sql", "SELECT 1")
        self.command("git", "init", "-q")
        self.command("git", "config", "user.name", "Test")
        self.command("git", "config", "user.email", "test@example.invalid")
        self.command("git", "add", ".")
        self.command("git", "commit", "-qm", "baseline")
        self.command("./scripts/install-git-hooks")

    def write(self, rel, data):
        """Create a fixture file relative to the isolated repository."""
        dest = self.root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(data)

    def command(self, *args, ok=True, cwd=None):
        """Run a repository command and assert the expected exit status."""
        result = subprocess.run(
            args,
            cwd=cwd or self.root,
            capture_output=True,
            text=True,
            env={
                **os.environ,
                "WATERMARK_PYTHON": sys.executable,
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_CONFIG_GLOBAL": os.devnull,
            },
        )
        self.assertEqual(result.returncode == 0, ok, result)
        return result

    def report(self, ok=True, cwd=None):
        """Run the staged gate and decode its structured report."""
        out = self.command("./scripts/check-staged", ok=ok, cwd=cwd).stdout
        return json.JSONDecoder().raw_decode(out)[0]

    def test_staged_semantic_regression(self) -> None:
        """Reject a staged semantic failure even when the worktree has a passing fix."""
        test = "tests/test_semantic.py"
        self.write(
            test,
            "import unittest\nclass Check(unittest.TestCase):\n    def test_metric(self): self.fail('bad total')\n",
        )
        self.command("git", "add", test)
        self.write(test, "import unittest\nclass Check(unittest.TestCase):\n    def test_metric(self): pass\n")
        self.assertIn("bad total", str(self.report(ok=False)))
        self.command("git", "add", test)
        self.assertEqual(self.report()["diagnostics"], [])

    def test_staged_bundle_regression(self) -> None:
        """A failing staged semantic compiler test must block even a clean worktree."""
        self.write(
            "tests/test_semantic.py", "import unittest\nclass Test(unittest.TestCase):\n    def test_ok(self): pass\n"
        )
        self.write(
            "tests/test_bundle.py",
            "import unittest\nclass Test(unittest.TestCase):\n    def test_join(self): self.fail('duplicated revenue')\n",
        )
        self.command("git", "add", "tests")
        self.write("tests/test_bundle.py", "")
        self.assertIn("duplicated revenue", str(self.report(ok=False)))

    def test_readme_hook_uses_staged_map(self) -> None:
        """Keep rejecting a new source file until its purpose is also staged."""
        shutil.copy(APP / "harness/readme_maps.py", self.root / "harness/readme_maps.py")
        # This fixture exercises the real map checker on the isolated feature directory.
        self.write(
            "harness/repository_style.py",
            "def check_files(root, paths, **kwargs): return []\ndef type_check(root, paths): return []\n",
        )
        self.write("feature/entry.py", '"""Feature entry point."""')
        self.command("git", "add", ".")
        result = self.command("git", "commit", "-qm", "incomplete", ok=False)
        self.assertIn("feature/README.md", result.stdout + result.stderr)
        from harness.readme_maps import check_maps

        paths = list(map(Path, self.command("git", "ls-files").stdout.splitlines()))
        entries: dict[Path, set[str]] = {}
        for path in paths:
            for parent in path.parents:
                entries.setdefault(parent, set()).add(path.relative_to(parent).parts[0])
        for folder, names in entries.items():
            self.write(
                str(folder / "README.md"),
                "## Directory map\n"
                + "".join(f"| [{name}]({name}) | Fixture entry. |\n" for name in sorted(names) if name != "README.md"),
            )
        self.assertFalse(check_maps(self.root, paths + [d / "README.md" for d in entries]))
        self.assertIn(
            "README_MISSING",
            self.command("git", "commit", "-qm", "unstaged maps", ok=False).stderr + self.report(ok=False).__str__(),
        )
        self.command("git", "add", ".")
        self.command("git", "commit", "-qm", "complete maps")

    def test_staged_interface_requires_matching_documentation(self) -> None:
        """An unstaged setup guide cannot satisfy the hook for a changed launcher default."""
        from harness.documentation_impact import update_references

        self.write("watermark", "port=${WATERMARK_PORT:-8000}\n")
        self.write(
            "tests/test_semantic.py",
            "import unittest\nclass Check(unittest.TestCase):\n    def test_metric(self): pass\n",
        )
        self.write("docs/setup.md", "# Setup\n")
        update_references(self.root, write=True)
        self.command("git", "add", ".")
        self.command("git", "-c", "core.hooksPath=/dev/null", "commit", "-qm", "launcher")
        self.write("watermark", "port=${WATERMARK_PORT:-8001}\n")
        self.command("git", "add", "watermark")
        self.assertEqual(update_references(self.root)[0]["path"], "docs/setup.md")
        update_references(self.root, write=True)
        self.assertFalse(update_references(self.root))
        self.assertIn("DOC_INTERFACE_DRIFT", [issue["code"] for issue in self.report(ok=False)["diagnostics"]])
        self.command("git", "add", "docs/setup.md")
        self.command("git", "commit", "-qm", "updated launcher and guide")

    def test_cli_and_contract_references_follow_existing_declarations(self) -> None:
        """Changing an existing option or required contract field invalidates its own guide."""
        self.write(
            "cli.py",
            "import argparse\ndef parser():\n"
            "    app = argparse.ArgumentParser()\n"
            "    cmd = app.add_subparsers().add_parser('build')\n"
            "    cmd.add_argument('--budget', type=int, default=3)\n"
            "    return app\n",
        )
        self.write("harness/contracts.py", "TYPES = {'DATE'}\ndef validate(c): mapping(c, ['id'], 'contract')\n")
        self.command(sys.executable, "-m", "harness.documentation_impact", "--write")
        self.command("git", "add", ".")
        self.command("git", "commit", "-qm", "document interfaces")
        for name, before, after in [("cli.py", "default=3", "default=4"), ("harness/contracts.py", "'id'", "'name'")]:
            path = self.root / name
            # Same-size edits within one second can leave cached Python bytecode looking fresh.
            timestamp = path.stat().st_mtime_ns
            path.write_text(path.read_text().replace(before, after))
            os.utime(path, ns=(timestamp, timestamp))
        self.command("git", "add", "cli.py", "harness/contracts.py")
        diagnostics = self.report(ok=False)["diagnostics"]
        self.assertEqual({item["path"] for item in diagnostics}, {"docs/operations.md", "docs/contracts.md"})
        self.command(sys.executable, "-m", "harness.documentation_impact", "--write")
        self.command("git", "add", "docs")
        self.command("git", "commit", "-qm", "updated references")

    def test_partial_stage_and_real_commit(self) -> None:
        """Run the commit hook against staged bytes when the working copy contains different changes."""
        path = "demo/example/contracts/demo/contract.yaml"
        self.write(path, "bad")
        self.command("git", "add", path)
        self.write(path, "ok")
        self.write("harness/standards.py", "raise RuntimeError('working tree leak')")
        before = self.command("git", "diff", "--cached", "--binary").stdout
        self.assertEqual(self.report(ok=False)["pipelines"], ["demo/example/demo"])
        self.command("git", "commit", "-qm", "rejected", ok=False)
        self.assertEqual(before, self.command("git", "diff", "--cached", "--binary").stdout)
        self.assertEqual(self.command("git", "rev-list", "--count", "HEAD").stdout.strip(), "1")

    def test_deleted_contract_and_untracked_replacement(self) -> None:
        """Detect a removed contract even when an unstaged replacement exists on disk."""
        path = "demo/example/contracts/demo/contract.yaml"
        self.command("git", "rm", path)
        self.write(path, "ok")
        self.assertEqual(self.report(ok=False)["pipelines"], ["demo/example/demo"])

    def test_move_checks_source_and_destination(self) -> None:
        """Check both affected product locations when the index records a move."""
        source = "demo/example/contracts/demo/contract.yaml"
        dest = "contracts/new/contract.yaml"
        (self.root / dest).parent.mkdir()
        self.command("git", "mv", source, dest)
        self.assertEqual(set(self.report(ok=False)["pipelines"]), {"demo/example/demo", "new"})

    def test_shared_change_checks_all_in_linked_worktree(self) -> None:
        """Recheck every affected pipeline for shared changes in a linked worktree."""
        linked = self.root.parent / "linked"
        self.command("git", "worktree", "add", "--detach", str(linked))
        (linked / ".sqlfluff").write_text("staged")
        self.command("git", "add", ".sqlfluff", cwd=linked)
        self.assertEqual(set(self.report(cwd=linked)["pipelines"]), {"demo/example/demo", "root"})
        self.command("git", "commit", "-qm", "checked", cwd=linked)
        self.assertIn("no staged", self.command("./scripts/check-staged").stdout)

    def test_asset_policy_change_rechecks_untouched_source(self) -> None:
        """Run the revised asset policy against previously clean files when its configuration changes."""
        self.write(
            "harness/repository_style.py",
            "def check_files(root, paths, **kwargs):\n"
            "    return [{'code':'STALE_ASSET'}] if any(p.name=='untouched.css' for p in paths) else []\n"
            "def type_check(root, paths): return []\n",
        )
        self.write("untouched.css", "body{}")
        self.command("git", "add", ".")
        self.command("git", "-c", "core.hooksPath=/dev/null", "commit", "-qm", "create policy test")
        self.write("harness/asset_style.py", '"""Change how CSS is formatted."""\n')
        self.command("git", "add", "harness/asset_style.py")
        self.assertIn("STALE_ASSET", [i["code"] for i in self.report(ok=False)["diagnostics"]])

    def test_preserve_existing_hook(self) -> None:
        """Keep an existing hook's executable content when installing staged checks."""
        self.command("git", "config", "--unset", "core.hooksPath")
        hook = self.root / ".git/hooks/pre-commit"
        hook.write_text("#!/bin/sh\nexit 0\n")
        hook.chmod(0o755)
        self.command("./scripts/install-git-hooks", ok=False)
        self.assertEqual(hook.read_text(), "#!/bin/sh\nexit 0\n")

    def test_staged_sql_with_real_watermark_harness(self) -> None:
        """Exercise the real SQL gate on partially staged product transforms."""
        for rel in ["harness", "pipelines/common", "adapters", "controller", "watermark_alerts", "demo/equipment"]:
            shutil.copytree(
                APP / rel, self.root / rel, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__")
            )
        shutil.copy2(APP / ".sqlfluff", self.root / ".sqlfluff")
        self.write("docs/contracts.md", (APP / "docs/contracts.md").read_text())
        # The fixture combines selected real packages with synthetic directories.
        shutil.copy(APP / "mypy.ini", self.root / "mypy.ini")
        shutil.copy(APP / "demo/install.py", self.root / "demo/install.py")
        shutil.copy(APP / "cli.py", self.root / "cli.py")
        shutil.copy(APP / "docs/operations.md", self.root / "docs/operations.md")
        paths = self.command("git", "ls-files", "--cached", "--others", "--exclude-standard").stdout.splitlines()
        for folder in {parent for path in map(Path, paths) for parent in path.parents}:
            guide = self.root / folder / "README.md"
            if guide.exists() or folder.name == "checks":
                continue
            names = sorted(
                {Path(path).relative_to(folder).parts[0] for path in paths if Path(path).is_relative_to(folder)}
            )
            guide.write_text(
                "## Directory map\n" + "".join(f"| [{name}]({name}) | Fixture entry. |\n" for name in names)
            )

        self.command("git", "add", ".")
        # Isolate this test to the actual product and its current harness.
        self.command("git", "-c", "core.hooksPath=/dev/null", "commit", "-qm", "real harness")
        path = "demo/equipment/pipelines/trusted/equipment/transform.sql"
        valid = (self.root / path).read_text()
        self.write(path, "-- sqlfluff:rules:LT01\n" + valid)
        self.command("git", "add", path)
        self.write(path, valid)
        report = self.report(ok=False)
        self.assertEqual(report["pipelines"], ["demo/equipment/equipment"])
        self.assertIn("INLINE_CONFIG", [issue.get("code") for issue in report["diagnostics"]])
        self.write(path, "-- Approved SQL\n" + valid)
        self.command("git", "add", path)
        self.write(path, "broken working tree")
        self.assertEqual(self.report()["diagnostics"], [])
