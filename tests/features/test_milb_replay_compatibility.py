"""Adversarial coverage for authenticated legacy MiLB game replay."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import shutil
from typing import Any, Callable

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from baseball_app.training_readiness_audit import (
    TrainingReadinessAuditError,
    _Context,
    _compare_replayed_tables,
)
from baseball_core.milb_replay_compatibility import (
    CURRENT_GAME_SCHEMA,
    LEGACY_GAME_SCHEMA,
    LEGACY_GAME_SCHEMA_SHA256,
    LEGACY_ORDINARY_FINAL_PROFILE,
    MiLBReplayCompatibilityError,
    ORDINARY_FINAL_RESULT_SEMANTICS,
    PINNED_LEGACY_MANIFEST_SHA256S,
    project_legacy_ordinary_final_game_rows,
)


ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT_ROOT = ROOT / "var/mlb-platform/milb/snapshots"
LEGACY_2010 = "milb-2010-2010-9a8b0bc1c36e292e"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _arrow_schema(signature: tuple[tuple[str, str, bool], ...]) -> pa.Schema:
    types = {"string": pa.string(), "int64": pa.int64(), "bool": pa.bool_()}
    return pa.schema([
        pa.field(name, types[kind], nullable=nullable)
        for name, kind, nullable in signature
    ])


def _ordinary_rows(snapshot_dir: Path) -> tuple[dict, dict]:
    canonical = next(
        row for row in pq.read_table(snapshot_dir / "game.parquet").to_pylist()
        if row["completion_status"] == "terminal_final"
        and row["is_complete"] is True
        and row["is_partial"] is False
        and row["is_no_play"] is False
    )
    return canonical, {**canonical, **ORDINARY_FINAL_RESULT_SEMANTICS}


def _actual_legacy(snapshot_id: str) -> tuple[Path, dict, dict, dict]:
    snapshot_dir = SNAPSHOT_ROOT / snapshot_id
    if not snapshot_dir.is_dir():
        pytest.skip(f"pinned legacy snapshot is absent: {snapshot_id}")
    manifest = json.loads((snapshot_dir / "manifest.json").read_text(encoding="utf-8"))
    canonical, replayed = _ordinary_rows(snapshot_dir)
    return snapshot_dir, manifest, canonical, replayed


@dataclass(frozen=True)
class _PortableLegacySnapshot:
    platform_root: Path
    snapshot_dir: Path
    manifest: dict[str, Any]
    canonical_rows: tuple[dict[str, Any], ...]
    replayed_rows: tuple[dict[str, Any], ...]
    trusted_manifest_sha256: str


def _portable_legacy_row(index: int) -> dict[str, Any]:
    return {
        "source_id": "mlb_statsapi",
        "source_game_id": f"portable-{index}",
        "game_id": f"portable-game-{index}",
        "season": 2010,
        "official_date": "2010-04-01",
        "game_type": "R",
        "source_status": "Final",
        "completion_status": "terminal_final",
        "is_complete": True,
        "is_partial": False,
        "is_no_play": False,
        "away_team_id": "portable-away",
        "home_team_id": "portable-home",
        "raw_artifact": f"raw/portable-{index}.json",
    }


@pytest.fixture
def portable_legacy_snapshot_factory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> Callable[..., _PortableLegacySnapshot]:
    """Build a temporary immutable snapshot with a pin established before attacks."""

    def create(
        *,
        snapshot_id: str = "portable-legacy-ordinary-final-v1",
        actual_game_row_count: int = 1,
        declared_game_row_count: int | None = None,
    ) -> _PortableLegacySnapshot:
        platform_root = tmp_path / "mlb-platform"
        snapshot_dir = platform_root / "milb" / "snapshots" / snapshot_id
        snapshot_dir.mkdir(parents=True)
        canonical_rows = tuple(
            _portable_legacy_row(index) for index in range(actual_game_row_count)
        )
        replayed_rows = tuple(
            {**row, **ORDINARY_FINAL_RESULT_SEMANTICS}
            for row in canonical_rows
        )
        game_path = snapshot_dir / "game.parquet"
        pq.write_table(
            pa.Table.from_pylist(
                list(canonical_rows), schema=_arrow_schema(LEGACY_GAME_SCHEMA)
            ),
            game_path,
        )
        quarantine_path = snapshot_dir / "quarantine.json"
        quarantine_path.write_text(
            json.dumps([{"reason": "portable fixture"}], separators=(",", ":")),
            encoding="utf-8",
        )
        declared_game_row_count = (
            len(canonical_rows)
            if declared_game_row_count is None
            else declared_game_row_count
        )
        manifest = {
            "schema_version": "1.0.0",
            "snapshot_id": snapshot_id,
            "provenance": "real",
            "source_id": "mlb_statsapi",
            "artifacts": [
                {
                    "table": "game",
                    "path": str(game_path.relative_to(platform_root)),
                    "row_count": declared_game_row_count,
                    "sha256": _sha256(game_path),
                },
                {
                    "table": "quarantine",
                    "path": str(quarantine_path.relative_to(platform_root)),
                    "row_count": 1,
                    "sha256": _sha256(quarantine_path),
                },
            ],
        }
        manifest_path = snapshot_dir / "manifest.json"
        manifest_path.write_text(
            json.dumps(manifest, sort_keys=True, separators=(",", ":")),
            encoding="utf-8",
        )
        trusted_manifest_sha256 = _sha256(manifest_path)
        # T04 permits one test-local trusted pin. It is set before any attack and
        # is never recomputed after an attacked fixture has been created.
        monkeypatch.setitem(
            PINNED_LEGACY_MANIFEST_SHA256S, snapshot_id, trusted_manifest_sha256
        )
        return _PortableLegacySnapshot(
            platform_root=platform_root,
            snapshot_dir=snapshot_dir,
            manifest=manifest,
            canonical_rows=canonical_rows,
            replayed_rows=replayed_rows,
            trusted_manifest_sha256=trusted_manifest_sha256,
        )

    return create


@pytest.fixture
def portable_legacy_snapshot(
    portable_legacy_snapshot_factory: Callable[..., _PortableLegacySnapshot],
) -> _PortableLegacySnapshot:
    return portable_legacy_snapshot_factory()


def _portable_projection(
    snapshot: _PortableLegacySnapshot,
    *,
    canonical_schema: pa.Schema | None = None,
    canonical_rows: tuple[dict[str, Any], ...] | list[dict[str, Any]] | None = None,
    replayed_rows: tuple[dict[str, Any], ...] | list[dict[str, Any]] | None = None,
    manifest: dict[str, Any] | None = None,
):
    return project_legacy_ordinary_final_game_rows(
        snapshot_dir=snapshot.snapshot_dir,
        canonical_schema=(
            pq.read_schema(snapshot.snapshot_dir / "game.parquet")
            if canonical_schema is None
            else canonical_schema
        ),
        canonical_rows=(
            snapshot.canonical_rows if canonical_rows is None else canonical_rows
        ),
        replayed_rows=(
            snapshot.replayed_rows if replayed_rows is None else replayed_rows
        ),
        manifest=snapshot.manifest if manifest is None else manifest,
    )


def _portable_context(snapshot: _PortableLegacySnapshot) -> _Context:
    return _Context(snapshot.platform_root, snapshot.platform_root / "repository")


@pytest.mark.parametrize(
    "snapshot_id", tuple(PINNED_LEGACY_MANIFEST_SHA256S)
)
def test_each_actual_legacy_manifest_authenticates_all_artifacts(snapshot_id: str) -> None:
    snapshot_dir, manifest, canonical, replayed = _actual_legacy(snapshot_id)
    projection = project_legacy_ordinary_final_game_rows(
        snapshot_dir=snapshot_dir,
        canonical_schema=pq.read_schema(snapshot_dir / "game.parquet"),
        canonical_rows=[canonical],
        replayed_rows=[replayed],
        manifest=manifest,
    )
    assert projection is not None
    assert projection.rows == (canonical,)
    assert projection.profile.profile_id == LEGACY_ORDINARY_FINAL_PROFILE
    assert projection.profile.snapshot_id == snapshot_id
    assert projection.profile.manifest_sha256 == PINNED_LEGACY_MANIFEST_SHA256S[snapshot_id]
    assert projection.profile.manifest_sha256 == _sha256(snapshot_dir / "manifest.json")
    assert projection.profile.schema_sha256 == LEGACY_GAME_SCHEMA_SHA256
    assert projection.profile.artifact_count == len(manifest["artifacts"])


@pytest.mark.parametrize(
    ("side", "field", "value"),
    (
        ("replayed", "performance_status", "not_played"),
        ("replayed", "official_result_basis", "administrative_forfeit"),
        ("replayed", "official_result_reason", "Ineligible"),
        ("canonical", "completion_status", "not_played"),
        ("canonical", "is_complete", False),
        ("canonical", "is_partial", True),
        ("canonical", "is_no_play", True),
    ),
)
def test_legacy_profile_rejects_nonordinary_result_semantics(
    side: str, field: str, value: object
) -> None:
    snapshot_dir, manifest, canonical, replayed = _actual_legacy(LEGACY_2010)
    target = canonical if side == "canonical" else replayed
    target[field] = value
    with pytest.raises(MiLBReplayCompatibilityError, match="ordinary|result semantics"):
        project_legacy_ordinary_final_game_rows(
            snapshot_dir=snapshot_dir,
            canonical_schema=pq.read_schema(snapshot_dir / "game.parquet"),
            canonical_rows=[canonical],
            replayed_rows=[replayed],
            manifest=manifest,
        )


@pytest.mark.parametrize(
    "attack", ("partial_schema", "additional_schema", "partial_triplet")
)
def test_portable_partial_or_additional_schema_deltas_reject(
    portable_legacy_snapshot: _PortableLegacySnapshot, attack: str
) -> None:
    legacy_schema = pq.read_schema(portable_legacy_snapshot.snapshot_dir / "game.parquet")
    canonical = [dict(row) for row in portable_legacy_snapshot.canonical_rows]
    replayed = [dict(row) for row in portable_legacy_snapshot.replayed_rows]
    if attack == "partial_schema":
        legacy_schema = legacy_schema.remove(0)
        canonical[0].pop("source_id")
    elif attack == "additional_schema":
        legacy_schema = legacy_schema.append(pa.field("unversioned_fact", pa.string()))
        canonical[0]["unversioned_fact"] = "value"
    else:
        replayed[0].pop("official_result_reason")
    with pytest.raises(MiLBReplayCompatibilityError, match="unsupported"):
        _portable_projection(
            portable_legacy_snapshot,
            canonical_schema=legacy_schema,
            canonical_rows=canonical,
            replayed_rows=replayed,
        )


def test_portable_current_schema_is_recognized_without_legacy_projection(
    tmp_path: Path,
) -> None:
    row = {
        name: (2025 if kind == "int64" else False if kind == "bool" else "value")
        for name, kind, _nullable in CURRENT_GAME_SCHEMA
    }
    row.update(
        completion_status="terminal_final",
        performance_status="completed_on_field",
        official_result_basis="on_field",
        official_result_reason=None,
        is_complete=True,
        is_partial=False,
        is_no_play=False,
    )
    assert project_legacy_ordinary_final_game_rows(
        snapshot_dir=tmp_path,
        canonical_schema=_arrow_schema(CURRENT_GAME_SCHEMA),
        canonical_rows=[row],
        replayed_rows=[dict(row)],
    ) is None


def test_portable_legacy_snapshot_authenticates_all_artifacts(
    portable_legacy_snapshot: _PortableLegacySnapshot,
) -> None:
    projection = _portable_projection(portable_legacy_snapshot)
    assert projection is not None
    assert projection.rows == portable_legacy_snapshot.canonical_rows
    assert projection.profile.profile_id == LEGACY_ORDINARY_FINAL_PROFILE
    assert projection.profile.snapshot_id == portable_legacy_snapshot.snapshot_dir.name
    assert (
        projection.profile.manifest_sha256
        == portable_legacy_snapshot.trusted_manifest_sha256
    )
    assert (
        _sha256(portable_legacy_snapshot.snapshot_dir / "manifest.json")
        == portable_legacy_snapshot.trusted_manifest_sha256
    )
    assert projection.profile.schema_sha256 == LEGACY_GAME_SCHEMA_SHA256
    assert projection.profile.artifact_count == len(portable_legacy_snapshot.manifest["artifacts"])


@pytest.mark.parametrize(
    ("side", "field", "value"),
    (
        ("replayed", "performance_status", "not_played"),
        ("replayed", "official_result_basis", "administrative_forfeit"),
        ("replayed", "official_result_reason", "Ineligible"),
        ("canonical", "completion_status", "not_played"),
        ("canonical", "is_complete", False),
        ("canonical", "is_partial", True),
        ("canonical", "is_no_play", True),
    ),
)
def test_portable_legacy_profile_rejects_nonordinary_result_semantics(
    portable_legacy_snapshot: _PortableLegacySnapshot,
    side: str,
    field: str,
    value: object,
) -> None:
    canonical = [dict(row) for row in portable_legacy_snapshot.canonical_rows]
    replayed = [dict(row) for row in portable_legacy_snapshot.replayed_rows]
    target = canonical if side == "canonical" else replayed
    target[0][field] = value
    with pytest.raises(MiLBReplayCompatibilityError, match="ordinary|result semantics"):
        _portable_projection(
            portable_legacy_snapshot,
            canonical_rows=canonical,
            replayed_rows=replayed,
        )


def test_portable_rehashed_manifest_is_not_a_new_compatibility_pin(
    portable_legacy_snapshot: _PortableLegacySnapshot,
) -> None:
    manifest_path = portable_legacy_snapshot.snapshot_dir / "manifest.json"
    manifest_path.write_bytes(manifest_path.read_bytes() + b" ")
    rehashed_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    with pytest.raises(MiLBReplayCompatibilityError, match="not independently pinned"):
        _portable_projection(portable_legacy_snapshot, manifest=rehashed_manifest)


def test_portable_altered_non_game_artifact_rejects_before_projection(
    portable_legacy_snapshot: _PortableLegacySnapshot,
) -> None:
    artifact_path = portable_legacy_snapshot.snapshot_dir / "quarantine.json"
    artifact_path.write_bytes(artifact_path.read_bytes() + b" ")
    with pytest.raises(MiLBReplayCompatibilityError, match="artifact hash differs"):
        _portable_projection(portable_legacy_snapshot)


def test_portable_declared_artifact_row_count_rejects_before_projection(
    portable_legacy_snapshot_factory: Callable[..., _PortableLegacySnapshot],
) -> None:
    snapshot = portable_legacy_snapshot_factory(
        snapshot_id="portable-legacy-row-count-v1",
        actual_game_row_count=2,
        declared_game_row_count=1,
    )
    with pytest.raises(MiLBReplayCompatibilityError, match="artifact row count differs"):
        _portable_projection(snapshot)


def test_portable_shared_field_change_rejects_after_authentication(
    portable_legacy_snapshot: _PortableLegacySnapshot,
) -> None:
    replayed = [dict(row) for row in portable_legacy_snapshot.replayed_rows]
    replayed[0]["source_status"] = "tampered"
    with pytest.raises(
        TrainingReadinessAuditError,
        match="canonical game differs from raw-source normalization replay",
    ):
        _compare_replayed_tables(
            _portable_context(portable_legacy_snapshot),
            portable_legacy_snapshot.manifest,
            {"game": replayed},
            ("game",),
            milb_game_replay=True,
        )


def test_rehashed_legacy_manifest_is_not_a_new_compatibility_pin(tmp_path: Path) -> None:
    source, _manifest, canonical, replayed = _actual_legacy(LEGACY_2010)
    snapshot_dir = tmp_path / "milb/snapshots" / LEGACY_2010
    shutil.copytree(source, snapshot_dir)
    manifest_path = snapshot_dir / "manifest.json"
    manifest_path.write_bytes(manifest_path.read_bytes() + b" ")
    with pytest.raises(MiLBReplayCompatibilityError, match="not independently pinned"):
        project_legacy_ordinary_final_game_rows(
            snapshot_dir=snapshot_dir,
            canonical_schema=pq.read_schema(snapshot_dir / "game.parquet"),
            canonical_rows=[canonical],
            replayed_rows=[replayed],
            manifest=json.loads(manifest_path.read_text(encoding="utf-8")),
        )


def test_any_altered_declared_artifact_rejects_before_projection(tmp_path: Path) -> None:
    source, manifest, canonical, replayed = _actual_legacy(LEGACY_2010)
    snapshot_dir = tmp_path / "milb/snapshots" / LEGACY_2010
    shutil.copytree(source, snapshot_dir)
    (snapshot_dir / "quarantine.json").write_bytes(
        (snapshot_dir / "quarantine.json").read_bytes() + b" "
    )
    with pytest.raises(MiLBReplayCompatibilityError, match="artifact hash differs"):
        project_legacy_ordinary_final_game_rows(
            snapshot_dir=snapshot_dir,
            canonical_schema=pq.read_schema(snapshot_dir / "game.parquet"),
            canonical_rows=[canonical],
            replayed_rows=[replayed],
            manifest=manifest,
        )
