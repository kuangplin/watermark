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

    def setUp(self):
        """Initialize a temporary repository with the real hook and controlled gates."""
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "repo"
        self.root.mkdir()
        for rel in ["scripts", ".githooks"]:
            shutil.copytree(APP / rel, self.root / rel)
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
        self.write("harness/repository_style.py", "def check_files(root, paths, **kwargs): return []")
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

    def test_partial_stage_and_real_commit(self):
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

    def test_deleted_contract_and_untracked_replacement(self):
        """Detect a removed contract even when an unstaged replacement exists on disk."""
        path = "demo/example/contracts/demo/contract.yaml"
        self.command("git", "rm", path)
        self.write(path, "ok")
        self.assertEqual(self.report(ok=False)["pipelines"], ["demo/example/demo"])

    def test_move_checks_source_and_destination(self):
        """Check both affected product locations when the index records a move."""
        source = "demo/example/contracts/demo/contract.yaml"
        dest = "contracts/new/contract.yaml"
        (self.root / dest).parent.mkdir()
        self.command("git", "mv", source, dest)
        self.assertEqual(set(self.report(ok=False)["pipelines"]), {"demo/example/demo", "new"})

    def test_shared_change_checks_all_in_linked_worktree(self):
        """Recheck every affected pipeline for shared changes in a linked worktree."""
        linked = self.root.parent / "linked"
        self.command("git", "worktree", "add", "--detach", str(linked))
        (linked / ".sqlfluff").write_text("staged")
        self.command("git", "add", ".sqlfluff", cwd=linked)
        self.assertEqual(set(self.report(cwd=linked)["pipelines"]), {"demo/example/demo", "root"})
        self.command("git", "commit", "-qm", "checked", cwd=linked)
        self.assertIn("no staged", self.command("./scripts/check-staged").stdout)

    def test_asset_policy_change_rechecks_untouched_source(self):
        """Run the revised asset policy against previously clean files when its configuration changes."""
        self.write(
            "harness/repository_style.py",
            "def check_files(root, paths, **kwargs):\n"
            "    return [{'code':'STALE_ASSET'}] if any(p.name=='untouched.css' for p in paths) else []\n",
        )
        self.write("untouched.css", "body{}")
        self.command("git", "add", ".")
        self.command("git", "-c", "core.hooksPath=/dev/null", "commit", "-qm", "create policy test")
        self.write("harness/asset_style.py", '"""Change how CSS is formatted."""\n')
        self.command("git", "add", "harness/asset_style.py")
        self.assertIn("STALE_ASSET", [i["code"] for i in self.report(ok=False)["diagnostics"]])

    def test_preserve_existing_hook(self):
        """Keep an existing hook's executable content when installing staged checks."""
        self.command("git", "config", "--unset", "core.hooksPath")
        hook = self.root / ".git/hooks/pre-commit"
        hook.write_text("#!/bin/sh\nexit 0\n")
        hook.chmod(0o755)
        self.command("./scripts/install-git-hooks", ok=False)
        self.assertEqual(hook.read_text(), "#!/bin/sh\nexit 0\n")

    def test_staged_sql_with_real_watermark_harness(self):
        """Exercise the real SQL gate on partially staged product transforms."""
        for rel in ["harness", "pipelines/common", "adapters", "demo/equipment"]:
            shutil.copytree(
                APP / rel, self.root / rel, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__")
            )
        shutil.copy2(APP / ".sqlfluff", self.root / ".sqlfluff")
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
