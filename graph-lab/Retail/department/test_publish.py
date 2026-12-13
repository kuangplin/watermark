"""Replay the public commands in a fresh project. Never mutate the demo."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from publish import bootstrap, root


class Bootstrap(TestCase):
    def test_cli_failure_restores_directory(self) -> None:
        original = Path.cwd()
        with TemporaryDirectory() as folder, patch("publish.subprocess.run") as command:
            command.return_value.returncode = 1
            command.return_value.stderr = "failed init"
            command.return_value.stdout = ""
            with self.assertRaisesRegex(SystemExit, "failed init"):
                bootstrap(Path(folder))
            self.assertEqual(Path.cwd(), original)

    def test_fresh_project_and_replay(self) -> None:
        with TemporaryDirectory() as folder:
            project = Path(folder)
            bootstrap(project)
            files = sorted(project.glob("pipelines/*/input.csv"))
            self.assertEqual(len(files), 9)
            for file in files:
                self.assertEqual(
                    file.read_bytes(), (root / "project" / file.relative_to(project)).read_bytes()
                )
            log = project / "commands.jsonl"
            previous = log.read_bytes()
            bootstrap(project)
            self.assertEqual(previous, log.read_bytes())
