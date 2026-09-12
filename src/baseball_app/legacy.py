"""Read-only preservation checks for the pre-platform research artifacts."""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any


class LegacyManifestError(ValueError):
    """A legacy artifact differs from the recorded preservation manifest."""


LEGACY_DIRECTORIES = ("scripts", "reports", "data")
PRIOR_KIT_PLAN = "tasks/kits/minor-league-mlb-projection-platform/PLAN.md"


def repository_root() -> Path:
    return Path(__file__).resolve().parents[2]


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _tracked_paths(root: Path, commit: str) -> set[str]:
    result = subprocess.run(
        ["git", "-C", str(root), "ls-tree", "-r", "-z", "--name-only", commit],
        capture_output=True,
    )
    if result.returncode:
        raise LegacyManifestError(f"cannot read baseline commit: {commit}")
    return {item.decode("utf-8") for item in result.stdout.split(b"\0") if item}


def _required_legacy_paths(root: Path, baseline_commit: str) -> set[str]:
    """Return the original-HEAD scope, plus the mandatory prior-kit plan."""
    tracked = _tracked_paths(root, baseline_commit)
    required = {
        path
        for path in tracked
        if path.split("/", 1)[0] in LEGACY_DIRECTORIES
        and "__pycache__" not in Path(path).parts
        and not path.endswith((".pyc", ".pyo"))
    }
    required.add(PRIOR_KIT_PLAN)
    return required


def _valid_entry(entry: object) -> tuple[str, str, bool] | None:
    if not isinstance(entry, dict) or set(entry) != {"path", "sha256", "tracked", "category"}:
        return None
    path, digest, tracked = entry["path"], entry["sha256"], entry["tracked"]
    if (
        not isinstance(path, str)
        or not path
        or Path(path).is_absolute()
        or not isinstance(digest, str)
        or len(digest) != 64
        or any(character not in "0123456789abcdef" for character in digest)
        or type(tracked) is not bool
        or not isinstance(entry["category"], str)
        or not entry["category"]
    ):
        return None
    return path, digest, tracked


def check_manifest(manifest_path: Path, root: Path | None = None) -> list[str]:
    """Return all preservation failures without modifying any legacy artifact."""
    root = (root or repository_root()).resolve()
    manifest_path = manifest_path.resolve()
    try:
        payload: dict[str, Any] = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise LegacyManifestError(f"cannot read manifest {manifest_path}: {exc}") from exc

    if not isinstance(payload, dict) or payload.get("format_version") != 2:
        return ["unsupported or missing manifest format_version"]
    files = payload.get("files")
    required_paths = payload.get("required_paths")
    baseline_commit = payload.get("baseline_commit")
    if not isinstance(files, list) or not files:
        return ["manifest files must be a non-empty list"]
    if not isinstance(required_paths, list) or not all(isinstance(path, str) for path in required_paths):
        return ["manifest required_paths must be a list of paths"]
    if not isinstance(baseline_commit, str) or len(baseline_commit) != 40 or any(
        character not in "0123456789abcdef" for character in baseline_commit
    ):
        return ["manifest baseline_commit must be a full lowercase Git commit hash"]

    failures: list[str] = []
    tracked = _tracked_paths(root, baseline_commit)
    required = _required_legacy_paths(root, baseline_commit)
    if len(required_paths) != len(set(required_paths)):
        failures.append("manifest required_paths contains duplicates")
    if set(required_paths) != required:
        failures.append("manifest required_paths does not match the frozen legacy scope")

    seen_paths: set[str] = set()
    for entry in files:
        parsed = _valid_entry(entry)
        if parsed is None:
            failures.append("manifest contains a malformed entry")
            continue
        path_text, expected_hash, expected_tracked = parsed
        if path_text in seen_paths:
            failures.append(f"manifest contains duplicate path: {path_text}")
            continue
        seen_paths.add(path_text)
        candidate = (root / path_text).resolve()
        try:
            candidate.relative_to(root)
        except ValueError:
            failures.append(f"path escapes repository: {path_text}")
            continue
        if not candidate.is_file():
            failures.append(f"missing: {path_text}")
            continue
        actual_hash = sha256_file(candidate)
        if actual_hash != expected_hash:
            failures.append(f"hash changed: {path_text}")
        if expected_tracked != (path_text in tracked):
            failures.append(f"tracked status changed: {path_text}")
    if seen_paths != required:
        failures.append("manifest files does not cover the frozen legacy scope")
    return failures
