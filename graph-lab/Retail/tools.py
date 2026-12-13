"""A deliberately narrow bridge from the local lab to Watermark's public CLI."""

import json, os, subprocess, time
from pathlib import Path

HOME = Path(__file__).resolve().parent
# The portable Meridian sample has no external checkout. Resolve it only for live commands.
checkout = HOME / "checkout.txt"
WM = Path(os.environ.get("WATERMARK_HOME") or (checkout.read_text().strip() if checkout.is_file() else HOME.parents[1]))
RUNTIME = HOME.parent / "Watermark-Lab/runtime"
PROJECT = Path(os.environ.get("WATERMARK_PROJECT", HOME / "project")).resolve()
ENV = dict(
    os.environ,
    PATH=str(WM) + os.pathsep + os.environ["PATH"],
    JAVA_HOME=str(next(RUNTIME.glob("jdk*/Contents/Home"), "")),
    ONTOP_CLI=str(RUNTIME / "ontop"),
)


def call(
    action: str,
    name: str = "",
    metric: str = "",
    group: str = "",
    condition: str = "",
    draft: str = "",
    project: Path = PROJECT,
) -> dict[str, object]:
    if action not in (
        "catalog",
        "query",
        "ontop",
        "explain",
        "discover",
        "impact",
        "history",
        "preview",
    ):
        raise ValueError("Unknown tool")
    args = ["semantic", action]
    if action != "catalog":
        data = call("catalog", project=project)["data"]
        if not isinstance(data, dict):
            raise ValueError("Invalid catalog")
        products = data["products"]
        if name not in products:
            raise ValueError("Unknown product")
        args.append(products[name]["spec"]["source"] if action == "impact" else name)
    if action == "query":
        args.extend(["--metric=" + metric, "--group-by=" + group, "--filter=" + condition])
    start = time.monotonic()
    p = subprocess.run(
        [WM / "watermark", *args],
        cwd=project,
        env=ENV,
        text=True,
        input=draft,
        capture_output=True,
        timeout=85,
    )
    if p.returncode:
        raise ValueError(p.stderr.strip()[-600:])
    return dict(
        command=args,
        seconds=round(time.monotonic() - start, 3),
        data=json.loads(p.stdout),
    )


def build_stage(project: Path, stage: str) -> dict[str, object]:
    if stage not in ("seed", "publish", "activate"):
        raise ValueError("Expected seed, publish or activate")
    p = subprocess.run(
        [WM / ".venv/bin/python", HOME / "build.py", project, stage],
        env=ENV,
        text=True,
        capture_output=True,
        timeout=360,
    )
    if p.returncode:
        raise ValueError((p.stdout + p.stderr)[-1200:])
    return dict(stage=stage, receipts=p.stdout.splitlines())
