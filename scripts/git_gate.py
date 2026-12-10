"""Run Watermark's fast checks against the content Git will commit."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory


def git(*args):
    return subprocess.check_output(["git", *args])


def product(path):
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


def export_index(root):
    """Read blobs directly to avoid worktree filters, eol conversion and index writes."""
    products = set()
    records = git("ls-files", "--stage", "-z").split(b"\0")
    with subprocess.Popen(["git", "cat-file", "--batch"], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE) as blobs:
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


def selected_products(products, changed):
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


def check_snapshot(root, products):
    # -I and a fresh interpreter keep working-tree modules out of staged checks.
    sys.path.insert(0, str(root))
    from harness.standards import product_check, python_check

    issues = python_check(root)
    for workspace, name in products:
        for issue in product_check(root / workspace, name):
            issues.append({**issue, "workspace": workspace, "pipeline": name})
    print(json.dumps({"pipelines": [str(Path(w) / n) for w, n in products],
                      "diagnostics": issues}, indent=2))
    return int(bool(issues))


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--snapshot":
        return check_snapshot(Path.cwd(), json.loads(sys.argv[2]))
    changed = [Path(os.fsdecode(p)) for p in
               git("diff", "--cached", "--no-renames", "--name-only", "-z").split(b"\0") if p]
    if not changed:
        print("Watermark: no staged changes.")
        return 0
    start = time.monotonic()
    with TemporaryDirectory(prefix="watermark-index-") as temp:
        root = Path(temp).resolve()
        products = selected_products(export_index(root), changed)
        selected = sorted((str(w), n) for w, n in products)
        result = subprocess.run([sys.executable, "-I", __file__, "--snapshot", json.dumps(selected)],
                                cwd=root)
    print(f"Watermark staged checks took {time.monotonic() - start:.2f}s.")
    return result.returncode


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, RuntimeError, ImportError) as error:
        print(f"Watermark staged checks failed: {error}", file=sys.stderr)
        sys.exit(1)
