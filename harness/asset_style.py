"""Format web assets, configuration, and shell entry points from the selected file tree."""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import typing
from pathlib import Path

from harness.metadata import parse_yaml, yaml_text


def shell_file(path: Path) -> bool:
    """Recognize shell entry points by extension or interpreter, including Git hooks."""
    if path.suffix in {".sh", ".bash", ".env"}:
        return True
    if path.suffix:
        return False
    with path.open("rb") as stream:
        return bool(re.match(rb"^#![^\n]*[ /](?:sh|bash)(?:\s|$)", stream.readline(256)))


def format_files(paths: typing.Iterable[Path], write: bool, checkout: Path) -> int:
    """Batch files per formatter and report any failed check without modifying files in check mode."""
    web = []
    shell = []
    failed = False
    for path in paths:
        if (
            path.is_symlink()
            or not path.is_file()
            or (
                path.is_relative_to("watermark_console/assets/markdown-it")
                or path.is_relative_to("watermark_console/assets/mermaid")
            )
        ):
            continue
        if path.suffix.lower() in {".js", ".cjs", ".mjs", ".css", ".html", ".json"}:
            web.append(path)
        elif path.suffix.lower() in {".yaml", ".yml"}:
            # Preserve the exact YAML emitted by the factory. Prettier handles other
            # authored layouts, including comments, flow-style fixtures and quoted strings.
            source = path.read_bytes()
            try:
                generated = yaml_text(parse_yaml(source)).encode("utf-8")
            except ValueError:
                # A general YAML asset can contain more than one document or use anchors.
                generated = None
            if source != generated:
                web.append(path)
        elif shell_file(path):
            shell.append(path)
        elif path.name in {"Dockerfile", ".dockerignore"} or path.suffix == ".dockerignore":
            # Preserve Docker heredoc content and significant whitespace in COPY and RUN.
            source = path.read_bytes()
            normalized = source.replace(b"\r\n", b"\n").rstrip(b"\n") + b"\n"
            if source != normalized:
                if write:
                    path.write_bytes(normalized)
                else:
                    print(f"{path}: expected LF line endings and a single final newline", file=sys.stderr)
                    failed = True
    if web:
        prettier = checkout / "node_modules/prettier/bin/prettier.cjs"
        if not prettier.is_file() or not shutil.which("node"):
            raise ValueError("Install Node.js and run npm ci --ignore-scripts in the checkout for Prettier.")
        args = [
            "node",
            str(prettier),
            "--no-config",
            "--no-editorconfig",
            "--ignore-path",
            os.devnull,
            "--write" if write else "--check",
            "--",
            *web,
        ]
        failed |= subprocess.run(args).returncode != 0
    if shell:
        shfmt = Path(sys.executable).with_name("shfmt")
        if not shfmt.is_file():
            raise ValueError("Install requirements-format-assets.txt in the selected Python environment for shfmt.")
        args = [shfmt, "-i", "4", "-ci", "-w" if write else "-l", *shell]
        result = subprocess.run(args, text=True, stdout=subprocess.PIPE)
        if result.stdout:
            print(result.stdout, end="")
        failed |= result.returncode != 0 or bool(result.stdout)
    return failed


def main() -> int:
    """Select check or write mode and locate tools independently of the working tree."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    parser.add_argument("paths", type=Path, nargs="*")
    options = parser.parse_args()
    checkout = Path(os.environ.get("WATERMARK_FORMAT_TOOLS", Path(__file__).resolve().parents[1]))
    try:
        return format_files(options.paths, options.write, checkout)
    except (OSError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return True


if __name__ == "__main__":
    sys.exit(main())
