"""Enforce static dependency directions for Watermark's authored Python modules."""

import ast
from importlib.util import resolve_name
from pathlib import Path

# New shared modules have the core role until their concrete responsibilities are reviewed.
MODULE_ROLES = {
    "demo.equipment.check_schedule": "schedule verification",
    "demo.store_returns.report": "consumer",
    "demo.store_returns.check_schedule": "schedule verification",
    "harness.fixtures": "fixture writer",
    "pipelines.common.health": "product health",
    "watermark_project.project": "author",
    "harness.acceptance": "acceptance",
    "harness.documentation_impact": "interface documentation",
    "harness.asset_style": "format adapter",
    "harness.pipeline": "delivery",
    "harness.repository_style": "format composition",
    "harness.sqlite_style": "format adapter",
    "harness.standards": "product checks",
    "harness.telemetry": "journal",
    "controller.agent": "worker request",
    "controller.jobs": "journal",
    "controller.runner": "build",
    "controller.verifier": "verification subprocess",
    "watermark_alerts.ports": "core",
    "watermark_alerts.outbox": "journal",
    "watermark_alerts.adapters": "notification adapter",
    "pipelines.common.completion": "journal",
    "pipelines.common.file_watch": "journal",
    "pipelines.common.sla_monitor": "deadline monitor",
    "pipelines.common.airflow_state": "journal",
    "pipelines.common.incremental": "incremental",
    "pipelines.common.product_dags": "scheduler",
    "pipelines.common.product_runtime": "warehouse runtime",
    "pipelines.common.release": "scheduled release",
    "environment.plugins.watermark_ui": "scheduler plugin",
    "cli": "operator",
}

# Every role can use core. Concrete imports require a declared edge.
EDGES = {
    "consumer": {"adapter", "database", "incremental", "scheduled release"},
    "schedule verification": {"consumer", "adapter", "database", "journal", "scheduled release"},
    "alert composition": {"notification adapter", "journal"},
    "notification adapter": {"journal", "network notification"},
    "deadline monitor": {"scheduled release", "journal", "database", "alert composition"},
    "adapter": {"adapter", "database", "process"},
    "journal": {"database"},
    "verification subprocess": {"process"},
    "warehouse runtime": {"adapter", "database", "journal"},
    "delivery": {"adapter", "journal", "warehouse runtime"},
    "incremental": {"adapter", "database", "warehouse runtime"},
    "scheduled release": {
        "verification subprocess",
        "journal",
        "database",
        "incremental",
        "warehouse runtime",
        "process",
    },
    "scheduler": {"airflow", "process"},
    "scheduler plugin": {"airflow"},
    "product entry": {"scheduler"},
    "format adapter": {"process"},
    "product checks": {"warehouse runtime", "process"},
    "interface documentation": {"operator"},
    "format composition": {"interface documentation", "format adapter", "product checks", "process"},
    "fixture writer": {"database"},
    "product health": {"scheduled release", "incremental", "adapter", "deadline monitor", "database"},
    "author": {"example", "build", "verification subprocess", "product checks", "journal"},
    "project": {
        "project",
        "author",
        "product health",
        "scheduled release",
        "warehouse runtime",
        "adapter",
        "database",
        "journal",
    },
    "acceptance": {
        "fixture writer",
        "journal",
        "delivery",
        "product checks",
        "database",
        "warehouse runtime",
        "process",
    },
    "build": {"adapter", "worker request", "verification subprocess", "journal", "delivery", "process"},
    "console": {
        "product health",
        "deadline monitor",
        "console",
        "adapter",
        "journal",
        "delivery",
        "incremental",
        "scheduled release",
        "database",
        "process",
    },
    "operator": {
        "verification subprocess",
        "build",
        "journal",
        "delivery",
        "acceptance",
        "product checks",
        "incremental",
        "process",
    },
    "example": {"operator", "journal", "scheduled release", "database", "process", "example"},
    "tool entry": {"interface documentation", "format composition", "product checks", "process"},
}

PACKAGE_ROLES = {
    "watermark_alerts": "alert composition",
    "smtplib": "network notification",
    "adapters": "adapter",
    "airflow": "airflow",
    "duckdb": "database",
    "sqlite3": "database",
    "subprocess": "process",
    "watermark_console": "console",
    "watermark_project": "project",
    "demo": "example",
    "environment": "core",
    "scripts": "tool entry",
    "pipelines": "core",
    "harness": "core",
    "controller": "core",
}


def role(module):
    """Classify a module or imported attribute by the closest declared module boundary."""
    parts = module.split(".")
    for index, part in enumerate(parts[:-1]):
        if part == "pipelines" and parts[index + 1] in {"raw", "trusted", "refined"}:
            return "product entry"
    while parts:
        prefix = ".".join(parts)
        if prefix in MODULE_ROLES:
            return MODULE_ROLES[prefix]
        if prefix in PACKAGE_ROLES:
            return PACKAGE_ROLES[prefix]
        parts.pop()
    return None


def imports(tree, package):
    """Resolve direct and from-imports, including aliases inside functions and conditionals."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for item in node.names:
                yield node, item.name
        if isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                try:
                    base = resolve_name("." * node.level + base, package)
                except ImportError:
                    continue
            for item in node.names:
                yield node, ".".join(filter(None, [base, item.name]))


def check_architecture(root, paths):
    """Read the selected Python sources and report each prohibited static import."""
    findings = []
    for path in sorted(map(Path, paths)):
        if path.suffix != ".py":
            continue
        module = ".".join(path.with_suffix("").parts)
        source = role(module)
        if source is None:
            continue
        try:
            tree = ast.parse((root / path).read_bytes(), filename=str(path))
        except SyntaxError:
            # The repository's syntax/documentation gate reports parsing failures.
            continue
        for node, target in imports(tree, module.rpartition(".")[0]):
            destination = role(target)
            if destination in (None, "core") or destination in EDGES.get(source, ()):
                continue
            findings.append(
                dict(
                    tool="watermark",
                    code="ARCH_IMPORT",
                    path=str(path),
                    line=node.lineno,
                    column=node.col_offset + 1,
                    message=f"{source} module {module} cannot import {target} ({destination}).",
                )
            )
    return findings
