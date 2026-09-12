from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable, Mapping

import pyarrow as pa
import pytest

from baseball_core.parquet import normalize_to_parquet
from baseball_core.publication import PublicationError, ReleasePublisher
from baseball_core.snapshots import attach_parquet_views, candidate_duckdb
from baseball_core.storage import CorruptArtifactError, sha256_file


def _candidate(publisher: ReleasePublisher, release_id: str, value: int) -> Path:
    candidate = publisher.candidate(release_id)
    with candidate_duckdb(candidate) as connection:
        connection.execute("CREATE TABLE values_table(value INTEGER)")
        connection.execute("INSERT INTO values_table VALUES (?)", [value])
    manifest = {"schema_version": "1.0.0", "artifacts": [{"path": "analytics.duckdb", "sha256": sha256_file(candidate / "analytics.duckdb")}]}
    (candidate / "manifest.json").write_text(json.dumps(manifest, sort_keys=True) + "\n")
    return candidate


class _PeopleNormalizer:
    table_name = "person"
    schema = pa.schema([pa.field("person_id", pa.string(), nullable=False), pa.field("name", pa.string())])

    def normalize(self, payload: bytes, metadata: Mapping[str, Any]) -> Iterable[Mapping[str, Any]]:
        del metadata
        return [{"person_id": "person-1", "name": payload.decode("utf-8")}]


def test_atomic_pointer_keeps_old_reader_during_candidate_and_new_publication(platform_root: Path) -> None:
    publisher = ReleasePublisher(platform_root)
    publisher.publish("r1", _candidate(publisher, "r1", 1))
    old_snapshot = publisher.current()
    old_connection = old_snapshot.open_duckdb()
    candidate = _candidate(publisher, "r2", 2)
    assert publisher.current().pointer.release_id == "r1"
    publisher.publish("r2", candidate)
    new_snapshot = publisher.current()
    with new_snapshot.open_duckdb() as new_connection:
        assert new_connection.execute("SELECT value FROM values_table").fetchone()[0] == 2
    assert old_connection.execute("SELECT value FROM values_table").fetchone()[0] == 1
    old_connection.close()


def test_published_duckdb_materializes_real_parquet_and_survives_candidate_move(platform_root: Path) -> None:
    publisher = ReleasePublisher(platform_root)
    publisher.publish("r1", _candidate(publisher, "r1", 1))
    old_connection = publisher.current().open_duckdb()

    candidate = publisher.candidate("r2")
    artifact = normalize_to_parquet(
        _PeopleNormalizer(),
        b"Ada Prospect",
        {},
        root=candidate,
        relative_path="people.parquet",
    )
    with candidate_duckdb(candidate) as connection:
        attach_parquet_views(connection, {"people": candidate / artifact.relative_path})
    manifest = {
        "schema_version": "1.0.0",
        "artifacts": [
            {"path": artifact.relative_path, "sha256": artifact.sha256},
            {"path": "analytics.duckdb", "sha256": sha256_file(candidate / "analytics.duckdb")},
        ],
    }
    (candidate / "manifest.json").write_text(json.dumps(manifest, sort_keys=True) + "\n")

    publisher.publish("r2", candidate)
    with publisher.current().open_duckdb() as connection:
        assert connection.execute("SELECT person_id, name FROM people").fetchone() == (
            "person-1",
            "Ada Prospect",
        )
    assert old_connection.execute("SELECT value FROM values_table").fetchone()[0] == 1
    old_connection.close()


def test_failed_candidate_verification_preserves_last_good(platform_root: Path) -> None:
    publisher = ReleasePublisher(platform_root)
    publisher.publish("good", _candidate(publisher, "good", 1))
    bad = _candidate(publisher, "bad", 2)
    (bad / "analytics.duckdb").write_bytes(b"interrupted")
    with pytest.raises(CorruptArtifactError):
        publisher.publish("bad", bad)
    assert publisher.current().pointer.release_id == "good"


def test_release_and_scratch_roots_cannot_mix(tmp_path: Path) -> None:
    first = ReleasePublisher(tmp_path / "one")
    second = ReleasePublisher(tmp_path / "two")
    candidate = _candidate(second, "foreign", 1)
    with pytest.raises((ValueError, PublicationError), match="root|candidate"):
        first.publish("foreign", candidate)


def test_pointer_and_manifest_corruption_are_detected(platform_root: Path) -> None:
    publisher = ReleasePublisher(platform_root)
    publisher.publish("r1", _candidate(publisher, "r1", 1))
    pointer = json.loads((platform_root / "CURRENT.json").read_text())
    pointer["manifest_sha256"] = "0" * 64
    (platform_root / "CURRENT.json").write_text(json.dumps(pointer))
    with pytest.raises(CorruptArtifactError):
        publisher.current()
