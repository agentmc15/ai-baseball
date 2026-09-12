from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pyarrow as pa
import pytest

from baseball_core.ledger import JobLedger
from baseball_core.parquet import normalize_to_parquet
from baseball_core.paths import contained_path, resolve_platform_root
from baseball_core.storage import CorruptArtifactError, ImmutableRawStore, LockUnavailableError, WriterLock


def test_root_precedence_and_traversal(platform_root: Path, tmp_path: Path) -> None:
    env_root = tmp_path / "environment"
    explicit = tmp_path / "explicit"
    assert resolve_platform_root(explicit, environ={"MLB_PLATFORM_ROOT": str(env_root)}) == explicit
    assert resolve_platform_root(None, environ={"MLB_PLATFORM_ROOT": str(env_root)}) == env_root
    assert resolve_platform_root(None, environ={}, cwd=tmp_path) == tmp_path / "var/mlb-platform"
    with pytest.raises(ValueError, match="escapes"):
        contained_path(platform_root, "../reports/audit.json")
    with pytest.raises(ValueError, match="relative"):
        contained_path(platform_root, tmp_path / "other/report.json")


def test_raw_payload_and_sidecar_are_immutable_and_corruption_is_detected(platform_root: Path) -> None:
    store = ImmutableRawStore(platform_root)
    artifact = store.put(
        source_id="mlb_statsapi",
        payload=b'{"gamePk":1}',
        retrieved_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
        source_revision="etag-1",
        request_url="https://statsapi.mlb.com/api/v1/sports",
        content_type="application/json",
    )
    assert store.read(artifact) == b'{"gamePk":1}'
    assert store.put(
        source_id="mlb_statsapi",
        payload=b'{"gamePk":1}',
        retrieved_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
        source_revision="etag-1",
        request_url="https://statsapi.mlb.com/api/v1/sports",
    ).payload_path == artifact.payload_path
    revision = store.put(
        source_id="mlb_statsapi",
        payload=b'{"gamePk":1}',
        retrieved_at=datetime(2024, 1, 1, 1, tzinfo=timezone.utc),
        source_revision="etag-2",
        request_url="https://statsapi.mlb.com/api/v1/sports",
    )
    assert revision.payload_path == artifact.payload_path
    assert revision.metadata_path != artifact.metadata_path
    (platform_root / artifact.payload_path).write_bytes(b"truncated")
    with pytest.raises(CorruptArtifactError):
        store.load(artifact.metadata_path)


@pytest.mark.parametrize(
    ("field", "replacement"),
    [
        ("retrieved_at", "2020-01-01T00:00:00Z"),
        ("request_url", "https://statsapi.mlb.com/api/v1/people"),
        ("source_revision", "backdated-revision"),
        ("source_id", "baseball_savant"),
        ("content_type", "text/csv"),
    ],
)
def test_raw_sidecar_lineage_tampering_cannot_reuse_snapshot_identity(
    platform_root: Path,
    field: str,
    replacement: str,
) -> None:
    store = ImmutableRawStore(platform_root)
    artifact = store.put(
        source_id="mlb_statsapi",
        payload=b'{"gamePk":1}',
        retrieved_at=datetime(2026, 9, 5, tzinfo=timezone.utc),
        source_revision="etag-1",
        request_url="https://statsapi.mlb.com/api/v1/sports",
        content_type="application/json",
    )
    sidecar = platform_root / artifact.metadata_path
    metadata = json.loads(sidecar.read_text(encoding="utf-8"))
    metadata[field] = replacement
    sidecar.write_text(json.dumps(metadata, sort_keys=True) + "\n", encoding="utf-8")

    with pytest.raises(CorruptArtifactError, match="sidecar identity"):
        store.load(artifact.metadata_path)


def test_writer_lock_has_single_owner_and_releases_on_error(platform_root: Path) -> None:
    with WriterLock(platform_root, "catalog"):
        with pytest.raises(LockUnavailableError):
            WriterLock(platform_root, "catalog").acquire()
    with pytest.raises(RuntimeError):
        with WriterLock(platform_root, "catalog"):
            raise RuntimeError("interrupted")
    with WriterLock(platform_root, "catalog"):
        pass


class PeopleNormalizer:
    table_name = "person"
    schema = pa.schema([("person_id", pa.string()), ("display_name", pa.string())])

    def normalize(self, payload: bytes, metadata: dict[str, object]):
        return json.loads(payload)["people"]


def test_parquet_interface_enforces_schema_and_unique_grain(platform_root: Path) -> None:
    artifact = normalize_to_parquet(
        PeopleNormalizer(),
        b'{"people":[{"person_id":"p1","display_name":"Jos\\u00e9"}]}',
        {},
        root=platform_root,
        relative_path="normalized/person/part.parquet",
    )
    assert artifact.row_count == 1
    assert len(artifact.sha256) == 64
    with pytest.raises(ValueError, match="duplicate person"):
        normalize_to_parquet(
            PeopleNormalizer(),
            b'{"people":[{"person_id":"p1","display_name":"A"},{"person_id":"p1","display_name":"B"}]}',
            {},
            root=platform_root,
            relative_path="normalized/person/bad.parquet",
        )


def test_sqlite_ledger_transitions_and_contains_artifact_paths(platform_root: Path) -> None:
    ledger = JobLedger(platform_root)
    ledger.create("j1", "ingest", {"season": 2024})
    ledger.transition("j1", "pending", "running")
    ledger.add_artifact("j1", "raw1", "raw/file.json", "a" * 64)
    ledger.transition("j1", "running", "succeeded")
    assert ledger.get("j1")["status"] == "succeeded"
    with pytest.raises(ValueError, match="escapes"):
        ledger.add_artifact("j1", "bad", "../other/report", "a" * 64)
