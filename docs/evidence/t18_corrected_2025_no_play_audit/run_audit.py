#!/usr/bin/env python3
"""Rerun the retained read-only audit programs from the repository root."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path


AUDIT_ROOT = Path(__file__).resolve().parent
REPO_ROOT = AUDIT_ROOT.parents[2]
MANIFEST_PATH = AUDIT_ROOT / "manifest.json"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    if Path.cwd().resolve() != REPO_ROOT:
        raise SystemExit(f"run from repository root: {REPO_ROOT}")

    manifest = json.loads(MANIFEST_PATH.read_bytes())
    environment = os.environ.copy()
    environment["PYTHONDONTWRITEBYTECODE"] = "1"

    for pin in manifest["input_pins"]:
        input_path = REPO_ROOT / pin["path"]
        if sha256(input_path) != pin["sha256"]:
            raise SystemExit(f"input pin mismatch: {pin['path']}")

    for entry in manifest["programs"]:
        program_path = AUDIT_ROOT / entry["program"]
        output_path = AUDIT_ROOT / entry["captured_output"]
        if sha256(program_path) != entry["program_sha256"]:
            raise SystemExit(f"program hash mismatch: {entry['program']}")
        if sha256(output_path) != entry["captured_output_sha256"]:
            raise SystemExit(f"captured output hash mismatch: {entry['captured_output']}")

        result = subprocess.run(
            [sys.executable, str(program_path)],
            cwd=REPO_ROOT,
            env=environment,
            capture_output=True,
            check=False,
        )
        sys.stdout.buffer.write(result.stdout)
        sys.stderr.buffer.write(result.stderr)
        sys.stderr.write(
            f"[{entry['id']}] exit={result.returncode} "
            f"stdout_sha256={hashlib.sha256(result.stdout).hexdigest()} "
            f"stderr_sha256={hashlib.sha256(result.stderr).hexdigest()}\n"
        )
        if result.returncode != entry["source_exit_code"]:
            raise SystemExit(f"audit program failed: {entry['program']}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
