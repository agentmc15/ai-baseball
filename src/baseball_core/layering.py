"""Static import-boundary validation used by the package scaffold.

The checker intentionally reads source rather than importing modules, so verification
does not execute application code or make a network request.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Iterable, Mapping


class LayerViolation(ValueError):
    """A package root or import does not satisfy the modular-monolith contract."""


PACKAGE_DEPENDENCIES: dict[str, frozenset[str]] = {
    "baseball_core": frozenset(),
    "mlb_engine": frozenset({"baseball_core"}),
    "milb_engine": frozenset({"baseball_core"}),
    "development_bridge": frozenset({"baseball_core", "mlb_engine", "milb_engine"}),
    "baseball_forecast": frozenset(
        {"baseball_core", "mlb_engine", "milb_engine", "development_bridge"}
    ),
    "baseball_app": frozenset(
        {
            "baseball_core",
            "mlb_engine",
            "milb_engine",
            "development_bridge",
            "baseball_forecast",
        }
    ),
}


def validate_package_roots(package_roots: Mapping[str, Path], repository_root: Path) -> None:
    """Require the six named package roots to be direct children of this repository."""
    repository_root = repository_root.resolve()
    expected = set(PACKAGE_DEPENDENCIES)
    if set(package_roots) != expected:
        raise LayerViolation(f"package roots must be exactly {sorted(expected)}")
    for package, root in package_roots.items():
        resolved = root.resolve()
        try:
            relative = resolved.relative_to(repository_root)
        except ValueError as exc:
            raise LayerViolation(f"{package} root escapes repository: {resolved}") from exc
        if relative.parts != ("src", package):
            raise LayerViolation(f"{package} has wrong package root: {resolved}")
        if not (resolved / "__init__.py").is_file():
            raise LayerViolation(f"{package} is missing __init__.py")


def _imports_from(source_file: Path) -> Iterable[str]:
    tree = ast.parse(source_file.read_text(encoding="utf-8"), filename=str(source_file))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name.split(".", 1)[0]
        elif isinstance(node, ast.ImportFrom) and node.module:
            yield node.module.split(".", 1)[0]


def validate_import_graph(package_roots: Mapping[str, Path], repository_root: Path) -> None:
    """Reject lower-layer cycles and imports that bypass the permitted graph."""
    validate_package_roots(package_roots, repository_root)
    platform_packages = set(PACKAGE_DEPENDENCIES)
    for package, root in package_roots.items():
        allowed = PACKAGE_DEPENDENCIES[package]
        for source_file in root.rglob("*.py"):
            for imported in _imports_from(source_file):
                if imported in platform_packages and imported != package and imported not in allowed:
                    raise LayerViolation(
                        f"{source_file}: {package} may not import {imported}; "
                        f"allowed: {sorted(allowed)}"
                    )
