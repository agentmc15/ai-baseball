"""Immutable local artifacts, writer locks, and checksum verification."""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import time
import uuid
from contextlib import AbstractContextManager
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from .contracts import require_utc
from .paths import contained_path


class StorageError(RuntimeError):
    pass


class CorruptArtifactError(StorageError):
    pass


class LockUnavailableError(StorageError):
    pass


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.parent / f".{path.name}.{uuid.uuid4().hex}.tmp"
    try:
        with temporary.open("xb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        directory_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        temporary.unlink(missing_ok=True)


@dataclass(frozen=True)
class RawArtifact:
    source_id: str
    payload_sha256: str
    payload_path: str
    metadata_path: str
    retrieved_at: str
    source_revision: str
    byte_count: int
    content_type: str | None
    request_url: str


def _validate_source_id(source_id: object) -> str:
    if not isinstance(source_id, str) or not source_id or "/" in source_id or source_id in {".", ".."}:
        raise ValueError("source_id must be a safe path component")
    return source_id


def _snapshot_id(
    *,
    source_id: str,
    payload_sha256: str,
    retrieved_at: datetime,
    source_revision: str,
    request_url: str,
    content_type: str | None,
) -> str:
    identity = json.dumps(
        {
            "payload_sha256": payload_sha256,
            "request_url": request_url,
            "retrieved_at": retrieved_at.isoformat(),
            "source_id": source_id,
            "source_revision": source_revision,
            "content_type": content_type,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    return sha256_bytes(identity)[:20]


class ImmutableRawStore:
    """Content-addressed gzip payloads with immutable JSON hash sidecars."""

    def __init__(self, root: Path):
        self.root = root.resolve(strict=False)

    def put(
        self,
        *,
        source_id: str,
        payload: bytes,
        retrieved_at: datetime,
        source_revision: str,
        request_url: str,
        content_type: str | None = None,
    ) -> RawArtifact:
        source_id = _validate_source_id(source_id)
        retrieved = require_utc(retrieved_at, "retrieved_at")
        digest = sha256_bytes(payload)
        prefix = Path("raw") / source_id / retrieved.strftime("%Y/%m/%d") / digest[:2]
        payload_path = contained_path(self.root, prefix / f"{digest}.bin.gz")
        snapshot_id = _snapshot_id(
            source_id=source_id,
            payload_sha256=digest,
            retrieved_at=retrieved,
            source_revision=source_revision,
            request_url=request_url,
            content_type=content_type,
        )
        metadata_path = contained_path(self.root, prefix / f"{digest}.{snapshot_id}.json")
        compressed = gzip.compress(payload, mtime=0)
        artifact = RawArtifact(
            source_id=source_id,
            payload_sha256=digest,
            payload_path=str(payload_path.relative_to(self.root)),
            metadata_path=str(metadata_path.relative_to(self.root)),
            retrieved_at=retrieved.isoformat().replace("+00:00", "Z"),
            source_revision=source_revision,
            byte_count=len(payload),
            content_type=content_type,
            request_url=request_url,
        )
        metadata = {"schema_version": "1.0.0", **asdict(artifact), "compression": "gzip"}
        encoded_metadata = (json.dumps(metadata, sort_keys=True, separators=(",", ":")) + "\n").encode()

        if payload_path.exists():
            try:
                existing_payload = gzip.decompress(payload_path.read_bytes())
            except (OSError, gzip.BadGzipFile, EOFError) as exc:
                raise CorruptArtifactError("existing content-addressed payload is corrupt") from exc
            if existing_payload != payload:
                raise CorruptArtifactError("content-addressed raw payload is inconsistent")
        else:
            _atomic_write(payload_path, compressed)

        if metadata_path.exists():
            existing = self.load(metadata_path.relative_to(self.root))
            if existing.payload_sha256 != digest:
                raise CorruptArtifactError("content-addressed raw artifact is inconsistent")
            return existing
        try:
            _atomic_write(metadata_path, encoded_metadata)
        except BaseException:
            # A content-addressed payload may be shared by another revision sidecar;
            # leaving it unreferenced is safe and a retry can complete the sidecar.
            raise
        return artifact

    def load(self, metadata_path: str | Path) -> RawArtifact:
        path = contained_path(self.root, metadata_path)
        try:
            metadata = json.loads(path.read_text(encoding="utf-8"))
            artifact = RawArtifact(**{key: metadata[key] for key in RawArtifact.__dataclass_fields__})
            if metadata.get("schema_version") != "1.0.0" or metadata.get("compression") != "gzip":
                raise ValueError("unsupported sidecar schema or compression")
            source_id = _validate_source_id(artifact.source_id)
            if not isinstance(artifact.payload_sha256, str) or len(artifact.payload_sha256) != 64:
                raise ValueError("invalid payload_sha256")
            if not isinstance(artifact.source_revision, str) or not artifact.source_revision:
                raise ValueError("invalid source_revision")
            if not isinstance(artifact.request_url, str) or not artifact.request_url:
                raise ValueError("invalid request_url")
            if artifact.content_type is not None and not isinstance(artifact.content_type, str):
                raise ValueError("invalid content_type")
            if not isinstance(artifact.byte_count, int) or isinstance(artifact.byte_count, bool) or artifact.byte_count < 0:
                raise ValueError("invalid byte_count")
            if not isinstance(artifact.retrieved_at, str):
                raise ValueError("invalid retrieved_at")
            retrieved = require_utc(datetime.fromisoformat(artifact.retrieved_at.replace("Z", "+00:00")), "retrieved_at")
        except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise CorruptArtifactError(f"invalid raw sidecar {path}: {exc}") from exc

        prefix = Path("raw") / source_id / retrieved.strftime("%Y/%m/%d") / artifact.payload_sha256[:2]
        expected_payload = contained_path(self.root, prefix / f"{artifact.payload_sha256}.bin.gz")
        snapshot_id = _snapshot_id(
            source_id=source_id,
            payload_sha256=artifact.payload_sha256,
            retrieved_at=retrieved,
            source_revision=artifact.source_revision,
            request_url=artifact.request_url,
            content_type=artifact.content_type,
        )
        expected_metadata = contained_path(
            self.root,
            prefix / f"{artifact.payload_sha256}.{snapshot_id}.json",
        )
        payload_path = contained_path(self.root, artifact.payload_path)
        if contained_path(self.root, artifact.metadata_path) != path or path != expected_metadata:
            raise CorruptArtifactError("sidecar identity does not match its path")
        if payload_path != expected_payload:
            raise CorruptArtifactError("payload identity does not match its path")
        try:
            payload = gzip.decompress(payload_path.read_bytes())
        except (OSError, gzip.BadGzipFile, EOFError) as exc:
            raise CorruptArtifactError(f"cannot decode raw payload {payload_path}: {exc}") from exc
        if len(payload) != artifact.byte_count or sha256_bytes(payload) != artifact.payload_sha256:
            raise CorruptArtifactError("raw payload checksum or byte count mismatch")
        return artifact

    def read(self, artifact: RawArtifact) -> bytes:
        verified = self.load(artifact.metadata_path)
        return gzip.decompress(contained_path(self.root, verified.payload_path).read_bytes())


class WriterLock(AbstractContextManager["WriterLock"]):
    """A process-local filesystem lease acquired through exclusive creation.

    Locks are never silently stolen.  Recovery tooling must inspect an abandoned
    lock explicitly, preventing two writers from believing they own a catalog.
    """

    def __init__(
        self,
        root: Path,
        name: str,
        *,
        timeout_seconds: float = 0,
        poll_seconds: float = 0.05,
        monotonic: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ):
        if not name or any(character not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-" for character in name):
            raise ValueError("lock name contains unsafe characters")
        self.path = contained_path(root, Path("locks") / f"{name}.lock")
        self.timeout_seconds = timeout_seconds
        self.poll_seconds = poll_seconds
        self.monotonic = monotonic
        self.sleep = sleep
        self._owned = False

    def acquire(self) -> "WriterLock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        started = self.monotonic()
        payload = json.dumps(
            {"pid": os.getpid(), "acquired_at": datetime.now(timezone.utc).isoformat()},
            sort_keys=True,
        ).encode()
        while True:
            try:
                descriptor = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(descriptor, "wb") as stream:
                    stream.write(payload)
                    stream.flush()
                    os.fsync(stream.fileno())
                self._owned = True
                return self
            except FileExistsError:
                if self.monotonic() - started >= self.timeout_seconds:
                    raise LockUnavailableError(f"writer lock is held: {self.path}")
                self.sleep(min(self.poll_seconds, self.timeout_seconds))

    def release(self) -> None:
        if self._owned:
            self.path.unlink(missing_ok=True)
            self._owned = False

    def __enter__(self) -> "WriterLock":
        return self.acquire()

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        self.release()
