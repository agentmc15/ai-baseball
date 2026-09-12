"""Explicit, root-contained platform path resolution."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Mapping


PLATFORM_ROOT_ENV = "MLB_PLATFORM_ROOT"


def resolve_platform_root(
    explicit_root: str | Path | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    cwd: Path | None = None,
) -> Path:
    """Resolve `--root` over environment over the repository-local default."""
    env = os.environ if environ is None else environ
    base = Path.cwd() if cwd is None else cwd
    chosen = explicit_root if explicit_root is not None else env.get(PLATFORM_ROOT_ENV)
    root = Path(chosen) if chosen else Path("var/mlb-platform")
    if not root.is_absolute():
        root = base / root
    return root.resolve(strict=False)


def contained_path(root: Path, relative: str | Path) -> Path:
    root = root.resolve(strict=False)
    value = Path(relative)
    if value.is_absolute():
        raise ValueError("platform paths must be relative to their explicit root")
    candidate = (root / value).resolve(strict=False)
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"path escapes platform root: {relative}") from exc
    return candidate


def require_same_root(root: Path, path: Path) -> Path:
    root = root.resolve(strict=False)
    resolved = path.resolve(strict=False)
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"path {resolved} belongs to a different platform root") from exc
    return resolved
