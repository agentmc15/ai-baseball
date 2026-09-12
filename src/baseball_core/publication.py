"""Candidate isolation and atomic last-good release publication."""

from __future__ import annotations

import json
import os
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

import duckdb

from .paths import contained_path, require_same_root
from .storage import CorruptArtifactError, WriterLock, sha256_file


_RELEASE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


class PublicationError(RuntimeError):
    pass


@dataclass(frozen=True)
class ReleasePointer:
    release_id: str
    manifest_path: str
    manifest_sha256: str
    published_at: str


@dataclass(frozen=True)
class Snapshot:
    root: Path
    pointer: ReleasePointer
    manifest: Mapping[str, Any]

    @property
    def release_dir(self) -> Path:
        return contained_path(self.root, Path("releases") / self.pointer.release_id)

    def path(self, relative_path: str | Path) -> Path:
        return contained_path(self.release_dir, relative_path)

    def open_duckdb(self, relative_path: str | Path = "analytics.duckdb") -> duckdb.DuckDBPyConnection:
        path = self.path(relative_path)
        if not path.is_file():
            raise PublicationError(f"snapshot database is missing: {path}")
        return duckdb.connect(str(path), read_only=True)


def _atomic_json(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    encoded = (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()
    temporary = path.parent / f".{path.name}.{uuid.uuid4().hex}.tmp"
    try:
        with temporary.open("xb") as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        descriptor = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
    finally:
        temporary.unlink(missing_ok=True)


class ReleasePublisher:
    def __init__(self, root: Path):
        self.root = root.resolve(strict=False)
        self.releases = contained_path(self.root, "releases")
        self.candidates = contained_path(self.root, "candidates")
        self.pointer_path = contained_path(self.root, "CURRENT.json")

    @staticmethod
    def _validate_release_id(release_id: str) -> None:
        if not _RELEASE_ID.fullmatch(release_id):
            raise ValueError("release_id must be one safe path component")

    def candidate(self, release_id: str) -> Path:
        self._validate_release_id(release_id)
        path = contained_path(self.root, Path("candidates") / release_id)
        path.mkdir(parents=True, exist_ok=False)
        return path

    def publish(self, release_id: str, candidate: Path, manifest_name: str = "manifest.json") -> ReleasePointer:
        self._validate_release_id(release_id)
        candidate = require_same_root(self.root, candidate)
        expected_candidate = contained_path(self.root, Path("candidates") / release_id)
        if candidate != expected_candidate or not candidate.is_dir():
            raise PublicationError("candidate must be the matching directory under this root")
        manifest_path = contained_path(candidate, manifest_name)
        self._verify_manifest(candidate, manifest_path)
        destination = contained_path(self.root, Path("releases") / release_id)

        with WriterLock(self.root, "publication"):
            if destination.exists():
                raise PublicationError(f"release already exists: {release_id}")
            destination.parent.mkdir(parents=True, exist_ok=True)
            os.replace(candidate, destination)
            final_manifest = contained_path(destination, manifest_name)
            pointer = ReleasePointer(
                release_id=release_id,
                manifest_path=str(final_manifest.relative_to(self.root)),
                manifest_sha256=sha256_file(final_manifest),
                published_at=datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            )
            _atomic_json(self.pointer_path, {"schema_version": "1.0.0", **pointer.__dict__})
        return pointer

    def _verify_manifest(self, candidate: Path, manifest_path: Path) -> Mapping[str, Any]:
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            artifacts = manifest["artifacts"]
        except (OSError, KeyError, json.JSONDecodeError, TypeError) as exc:
            raise PublicationError(f"invalid candidate manifest: {exc}") from exc
        if not isinstance(artifacts, list) or not artifacts:
            raise PublicationError("candidate manifest must name at least one artifact")
        seen: set[str] = set()
        for entry in artifacts:
            if not isinstance(entry, dict) or set(("path", "sha256")) - set(entry):
                raise PublicationError("each manifest artifact requires path and sha256")
            if not isinstance(entry["path"], str) or not isinstance(entry["sha256"], str):
                raise PublicationError("manifest artifact path and sha256 must be strings")
            try:
                path = contained_path(candidate, entry["path"])
            except (TypeError, ValueError) as exc:
                raise PublicationError(f"unsafe manifest artifact path: {entry['path']!r}") from exc
            relative = str(path.relative_to(candidate))
            if relative in seen:
                raise PublicationError(f"duplicate manifest artifact: {relative}")
            seen.add(relative)
            if not path.is_file() or sha256_file(path) != entry["sha256"]:
                raise CorruptArtifactError(f"candidate artifact failed verification: {relative}")
        return manifest

    def current(self) -> Snapshot:
        try:
            data = json.loads(self.pointer_path.read_text(encoding="utf-8"))
            pointer = ReleasePointer(**{key: data[key] for key in ReleasePointer.__dataclass_fields__})
        except (OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
            raise PublicationError(f"no valid published release: {exc}") from exc
        self._validate_release_id(pointer.release_id)
        manifest_path = contained_path(self.root, pointer.manifest_path)
        release_dir = contained_path(self.root, Path("releases") / pointer.release_id)
        try:
            manifest_valid = sha256_file(manifest_path) == pointer.manifest_sha256
        except OSError as exc:
            raise CorruptArtifactError("published release manifest is missing") from exc
        if manifest_path.parent != release_dir or not manifest_valid:
            raise CorruptArtifactError("release pointer or manifest checksum is invalid")
        manifest = self._verify_manifest(release_dir, manifest_path)
        return Snapshot(self.root, pointer, manifest)
