"""Keep the agent and operator setup paths connected to the executable entry points."""

import ast
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

from harness.documentation_impact import update_references

ROOT = Path(__file__).resolve().parents[1]


class OnboardingTests(unittest.TestCase):
    """Validate setup links and commands used by new operators."""

    def test_setup_links_and_commands_resolve(self) -> None:
        """Resolve setup documentation links and confirm the runtime installer is executable."""
        skill = ROOT / ".agents/skills/watermark-setup/SKILL.md"
        help_text = subprocess.check_output([ROOT / "watermark", "help"], text=True)
        for path in (
            ROOT / "AGENTS.md",
            ROOT / "README.md",
            ROOT / "ONBOARDING.md",
            ROOT / "docs/architecture.md",
            ROOT / "docs/projects.md",
            ROOT / "docs/setup.md",
            skill,
        ):
            source = path.read_text()
            for target in re.findall(r"\[[^\]]*\]\(([^)#]+)\)", source):
                if "://" not in target:
                    self.assertTrue((path.parent / target).exists(), (path, target))
            for command in re.findall(r"\./watermark ([a-z]+)\b", source):
                self.assertIn(command, help_text, path)
        self.assertTrue((ROOT / "scripts/install-runtime").stat().st_mode & 0o111)

    def test_agent_setup(self) -> None:
        """Validate command discovery and reject misspelled modes before any download."""
        launcher = ROOT / "watermark"
        for path in ("scripts/setup", "graph-lab/runtime.env", "graph-lab/setup-examples.sh"):
            subprocess.run(["bash", "-n", ROOT / path], check=True)
        for args, expected in [(("--help",), 0), (("unknown",), 2), (("all", "sample"), 2)]:
            result = subprocess.run([launcher, "setup", *args], capture_output=True, text=True)
            self.assertEqual(result.returncode, expected)
            self.assertIn("all|lab|sample", result.stdout + result.stderr)
        for guide in ("AGENTS.md", "README.md", ".agents/skills/watermark-setup/SKILL.md"):
            self.assertIn("./watermark setup", (ROOT / guide).read_text())

    def test_log_help_identifies_the_filter_key(self):
        """Point operators to the warehouse run identifier returned by status."""
        help_text = subprocess.check_output(
            [ROOT / "watermark", "logs", "--help"], text=True, env=dict(os.environ, WATERMARK_PYTHON=sys.executable)
        )
        self.assertIn("latest.run", help_text)

    def test_operator_references_match_the_checkout(self):
        """Compare the operator guides to the CLI, contract schema and launcher defaults."""
        self.assertEqual(update_references(ROOT), [])

    def test_up_rejects_stale_container_before_starting(self) -> None:
        """Require an explicit retained-volume upgrade for unknown runtime fingerprints."""
        with tempfile.TemporaryDirectory() as scratch:
            docker = Path(scratch) / "docker"
            docker.write_text(
                "#!/bin/sh\n"
                'case "$*" in\n'
                '  "info" | "inspect upgrade-test" | "container inspect upgrade-test") exit 0 ;;\n'
                '  *watermark.checkout*) echo "$CHECKOUT" ;;\n'
                "  *watermark.runtime*) echo legacy ;;\n"
                '  *) echo "unexpected Docker command: $*" >&2; exit 1 ;;\n'
                "esac\n"
            )
            docker.chmod(0o755)
            result = subprocess.run(
                [ROOT / "watermark", "up"],
                capture_output=True,
                text=True,
                env={
                    **os.environ,
                    "HOME": scratch,
                    "PATH": scratch + os.pathsep + os.environ["PATH"],
                    "CHECKOUT": str(ROOT),
                    "DOCKER_CONTEXT": "test",
                    "WATERMARK_INSTANCE": "upgrade-test",
                },
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn("./watermark upgrade", result.stderr)
            self.assertNotIn("unexpected Docker command", result.stderr)

    def test_environment_map_and_function_documentation(self) -> None:
        """Require the environment guide to index its files and every Python function to explain its role."""
        environment = ROOT / "environment"
        guide = (environment / "README.md").read_text()
        targets = set(re.findall(r"\[[^\]]*\]\(([^)#]+)\)", guide))
        for path in environment.rglob("*"):
            if not path.is_file() or "__pycache__" in path.parts or path.name in {"README.md", ".DS_Store"}:
                continue
            self.assertIn(path.relative_to(environment).as_posix(), targets)
            if path.suffix == ".py":
                module = ast.parse(path.read_text())
                self.assertTrue(ast.get_docstring(module), path)
                for fn in ast.walk(module):
                    if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        self.assertTrue(ast.get_docstring(fn), f"{path.name}: {fn.name}")
