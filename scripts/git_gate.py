"""Run Watermark's fast checks against the content Git will commit."""

import io
import json
import unittest
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional
from tempfile import TemporaryDirectory


def git(*args: str) -> bytes:
    """Read raw command output from the current Git repository."""
    return subprocess.check_output(["git", *args])


def product(path: Path) -> Optional[tuple[Path, str]]:
    """Identify the workspace and pipeline owning a staged product path."""
    if path.name == "README.md":
        return None
    parts = path.parts
    workspace = Path(".")
    if parts[:1] == ("demo",) and len(parts) >= 3:
        workspace = Path(*parts[:2])
        parts = parts[2:]
    if len(parts) >= 3:
        if parts[0] == "contracts":
            return workspace, parts[1]
        if parts[:2] == ("pipelines", "manifests"):
            return workspace, Path(parts[2]).stem
        if parts[0] == "pipelines" and parts[1] in {"raw", "trusted", "refined"}:
            return workspace, parts[2]
    return None


def export_index(root: Path) -> set[tuple[Path, str]]:
    """Read blobs directly to avoid worktree filters, eol conversion and index writes."""
    products = set()
    records = git("ls-files", "--stage", "-z").split(b"\0")
    with subprocess.Popen(["git", "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as blobs:
        assert blobs.stdin is not None and blobs.stdout is not None
        try:
            for record in filter(None, records):
                header, raw_path = record.split(b"\t", 1)
                mode, oid, stage = header.split()
                path = Path(os.fsdecode(raw_path))
                if stage != b"0" or mode not in {b"100644", b"100755", b"120000"}:
                    raise ValueError(f"Unsupported Git index entry for {path}: {header!r}")
                owner = product(path)
                if owner:
                    products.add(owner)
                dest = root / path
                dest.parent.mkdir(parents=True, exist_ok=True)
                blobs.stdin.write(oid + b"\n")
                blobs.stdin.flush()
                blob_id, kind, size = blobs.stdout.readline().split()
                if blob_id != oid or kind != b"blob":
                    raise ValueError(f"Missing Git blob for {path}")
                content = blobs.stdout.read(int(size))
                if blobs.stdout.read(1) != b"\n":
                    raise ValueError(f"Incomplete Git blob for {path}")
                if mode == b"120000":
                    target = os.fsdecode(content)
                    if os.path.isabs(target) or not (dest.parent / target).resolve().is_relative_to(root):
                        raise ValueError(f"Staged symlink points outside snapshot: {path}")
                    dest.symlink_to(target)
                else:
                    dest.write_bytes(content)
                    if mode == b"100755":
                        dest.chmod(0o755)
        finally:
            blobs.stdin.close()
    if blobs.returncode:
        raise ValueError("Could not read staged blobs")
    return products


def selected_products(products: set[tuple[Path, str]], changed: list[Path]) -> set[tuple[Path, str]]:
    """Determine which product checks a staged change requires."""
    selected = set()
    for path in changed:
        owner = product(path)
        if owner:
            selected.add(owner)
        elif path.parts[0] == "demo" and len(path.parts) >= 3:
            selected.update(p for p in products if p[0] == Path(*path.parts[:2]))
        elif path.parts[0] not in {"docs", ".agents"} and path.suffix != ".md":
            return products
    return products & selected


def semantic_checks(root: Path, paths: list[Path]) -> list[dict[str, str]]:
    """Run the staged fixtures with disposable DuckDB and no JVM or scheduler."""
    triggers = {
        "watermark",
        "requirements.txt",
        "adapters/ontop.py",
        "adapters/duckdb_analytics.py",
        "adapters/duckdb_snapshot.py",
        "tests/test_bundle.py",
        "tests/test_adoption.py",
        "scripts/git_gate.py",
        "scripts/check-staged",
        ".githooks/pre-commit",
        "tests/test_semantic.py",
        "tests/test_project.py",
    }
    if not any(str(p) in triggers or p.parts[0] == "watermark_project" for p in paths):
        return []
    for test in ("test_semantic.py", "test_bundle.py", "test_adoption.py"):
        file = root / "tests" / test
        if not file.is_file():
            if test == "test_semantic.py" or (root / "watermark_project").exists() or file.relative_to(root) in paths:
                return [{"code": "SEMANTIC_TESTS", "message": f"Missing tests/{test}"}]
            continue
        suite = unittest.TestLoader().discover(str(file.parent), pattern=file.name)
        output = io.StringIO()
        result = unittest.TextTestRunner(stream=output).run(suite)
        if not result.testsRun or result.skipped or not result.wasSuccessful():
            return [{"code": "SEMANTIC_TESTS", "message": output.getvalue()}]
    return []


def check_snapshot(root: Path, products: list[list[str]], changed: list[str], tool_root: Path) -> int:
    # -I and a fresh interpreter keep working-tree modules out of staged checks.
    """Load the exported tree and run its static feedback gates."""
    inventory = [p.relative_to(root) for p in root.rglob("*") if p.is_file()]
    sys.path.insert(0, str(root))
    from harness.standards import product_check, python_check

    from harness.repository_style import check_files, type_check

    paths = [Path(name) for name in changed]
    policy_files = {
        ".sqlfluff",
        "mypy.ini",
        "requirements-typecheck.txt",
        "package-lock.json",
        "package.json",
        "requirements.txt",
        "requirements-format-assets.txt",
        "scripts/format-assets",
        "scripts/format-code",
        "scripts/git_gate.py",
        "harness/code_docs.py",
        "harness/sqlite_style.py",
        "harness/metadata.py",
        "harness/repository_style.py",
        "harness/asset_style.py",
        "harness/architecture_rules.py",
        "harness/standards.py",
    }
    if any(str(path) in policy_files for path in paths):
        paths = sorted(p.relative_to(root) for p in root.rglob("*") if p.is_file())
    issues = check_files(root, paths, tool_root=tool_root)
    from harness.documentation_impact import update_references
    from harness.readme_maps import check_maps

    issues.extend(update_references(root))
    issues.extend(check_maps(root, inventory))
    issues.extend(python_check(root))
    issues.extend(type_check(root, inventory))
    if not issues:
        issues.extend(semantic_checks(root, [Path(name) for name in changed]))
    for workspace, name in products:
        for issue in product_check(root / workspace, name):
            issues.append({**issue, "workspace": workspace, "pipeline": name})
    print(json.dumps({"pipelines": [str(Path(w) / n) for w, n in products], "diagnostics": issues}, indent=2))
    return int(bool(issues))


def main() -> int:
    """Export the index or check a previously exported snapshot."""
    if len(sys.argv) == 5 and sys.argv[1] == "--snapshot":
        return check_snapshot(Path.cwd(), json.loads(sys.argv[2]), json.loads(sys.argv[3]), Path(sys.argv[4]))
    changed = [
        Path(os.fsdecode(p)) for p in git("diff", "--cached", "--no-renames", "--name-only", "-z").split(b"\0") if p
    ]
    if not changed:
        print("Watermark: no staged changes.")
        return 0
    start = time.monotonic()
    with TemporaryDirectory(prefix="watermark-index-") as temp:
        root = Path(temp).resolve()
        products = selected_products(export_index(root), changed)
        selected = sorted((str(w), n) for w, n in products)
        checkout = Path(__file__).resolve().parents[1]
        primary = Path(os.fsdecode(git("worktree", "list", "--porcelain", "-z").split(b"\0")[0][9:]))
        tools = checkout if (checkout / "node_modules").is_dir() else primary
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                str(root / "scripts/git_gate.py"),
                "--snapshot",
                json.dumps(selected),
                json.dumps(list(map(str, changed))),
                str(tools),
            ],
            cwd=root,
        )
    print(f"Watermark staged checks took {time.monotonic() - start:.2f}s.")
    return result.returncode


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, RuntimeError, ImportError) as error:
        print(f"Watermark staged checks failed: {error}", file=sys.stderr)
        sys.exit(1)
