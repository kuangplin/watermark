"""Keep the agent and operator setup paths connected to the executable entry points."""
from pathlib import Path
import re
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]


class OnboardingTests(unittest.TestCase):
    def test_setup_links_and_commands_resolve(self):
        skill = ROOT / ".agents/skills/watermark-setup/SKILL.md"
        help_text = subprocess.check_output([ROOT / "watermark", "help"], text=True)
        for path in (ROOT / "AGENTS.md", ROOT / "README.md", ROOT / "docs/setup.md", skill):
            source = path.read_text()
            for target in re.findall(r'\[[^\]]*\]\(([^)#]+)\)', source):
                if "://" not in target:
                    self.assertTrue((path.parent / target).exists(), (path, target))
            for command in re.findall(r'\./watermark ([a-z]+)\b', source):
                self.assertIn(command, help_text, path)
        self.assertTrue((ROOT / "scripts/install-runtime").stat().st_mode & 0o111)
