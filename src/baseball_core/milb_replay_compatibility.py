"""Authenticated compatibility for the pinned legacy MiLB game schema.

The historical snapshots admitted here predate three derived result-semantics
fields.  Compatibility is deliberately narrower than a general schema
projection: only independently pinned manifests with the exact legacy Arrow
schema and ordinary on-field finals can use it.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
from typing import Any, Mapping, Sequence

import pyarrow as pa
import pyarrow.parquet as pq


LEGACY_ORDINARY_FINAL_PROFILE = "milb_legacy_ordinary_final_v1"

PINNED_LEGACY_MANIFEST_SHA256S: Mapping[str, str] = {
    "milb-2010-2010-9a8b0bc1c36e292e": (
        "01db3a4f7928396b4752dc42f3364766be546a21b486f69b1c822c73ac588f14"
    ),
    "milb-2019-2019-e4e385911ca7f2ba": (
        "98f2e98de1d5c0d4cdb18dc93893484e2670b834c6322823313b83b50ab559eb"
    ),
    "milb-2025-2025-4e934fbfbaba9e63": (
        "235a866a2803764caa56aec72ac820cb9b5d96265fdf1089ab84f62e98b2547f"
    ),
}

LEGACY_GAME_SCHEMA: tuple[tuple[str, str, bool], ...] = (
    ("source_id", "string", True),
    ("source_game_id", "string", True),
    ("game_id", "string", True),
    ("season", "int64", True),
    ("official_date", "string", True),
    ("game_type", "string", True),
    ("source_status", "string", True),
    ("completion_status", "string", True),
    ("is_complete", "bool", True),
    ("is_partial", "bool", True),
    ("is_no_play", "bool", True),
    ("away_team_id", "string", True),
    ("home_team_id", "string", True),
    ("raw_artifact", "string", True),
)

CURRENT_GAME_SCHEMA: tuple[tuple[str, str, bool], ...] = (
    *LEGACY_GAME_SCHEMA[:8],
    ("performance_status", "string", True),
    ("official_result_basis", "string", True),
    ("official_result_reason", "string", True),
    *LEGACY_GAME_SCHEMA[8:],
)

RESULT_SEMANTICS_FIELDS = (
    "performance_status",
    "official_result_basis",
    "official_result_reason",
)
ORDINARY_FINAL_RESULT_SEMANTICS: Mapping[str, Any] = {
    "performance_status": "completed_on_field",
    "official_result_basis": "on_field",
    "official_result_reason": None,
}


class MiLBReplayCompatibilityError(ValueError):
    """A game replay attempted an unauthenticated or unsupported projection."""


@dataclass(frozen=True)
class AuthenticatedLegacyGameProfile:
    profile_id: str
    snapshot_id: str
    manifest_sha256: str
    schema_sha256: str
    artifact_count: int


@dataclass(frozen=True)
class LegacyGameProjection:
    rows: tuple[dict[str, Any], ...]
    profile: AuthenticatedLegacyGameProfile


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def replay_compatibility_sha256() -> str:
    """Return the digest bound by newly produced replay evidence."""
    return _sha256(Path(__file__))


def milb_normalizer_sha256() -> str:
    """Return the source-file digest for the normalizer used by both consumers."""
    from milb_engine import statsapi_milb

    return _sha256(Path(statsapi_milb.__file__))


def _schema_signature(schema: pa.Schema) -> tuple[tuple[str, str, bool], ...]:
    if schema.metadata is not None or any(field.metadata is not None for field in schema):
        raise MiLBReplayCompatibilityError(
            "unsupported MiLB game replay schema metadata"
        )
    return tuple((field.name, str(field.type), field.nullable) for field in schema)


def _schema_sha256(signature: tuple[tuple[str, str, bool], ...]) -> str:
    payload = json.dumps(signature, separators=(",", ":"), ensure_ascii=False).encode()
    return hashlib.sha256(payload).hexdigest()


LEGACY_GAME_SCHEMA_SHA256 = _schema_sha256(LEGACY_GAME_SCHEMA)


def _row_fields(rows: Sequence[Mapping[str, Any]], label: str) -> frozenset[str]:
    if not rows:
        return frozenset()
    fields = frozenset(rows[0])
    if any(frozenset(row) != fields for row in rows):
        raise MiLBReplayCompatibilityError(
            f"unsupported MiLB game replay {label} row schema"
        )
    return fields


def _platform_root(snapshot_dir: Path) -> Path:
    resolved = snapshot_dir.resolve()
    if resolved.parent.name != "snapshots" or resolved.parent.parent.name != "milb":
        raise MiLBReplayCompatibilityError(
            "legacy MiLB replay snapshot is outside the canonical platform layout"
        )
    return resolved.parents[2]


def _json_row_count(path: Path) -> int:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MiLBReplayCompatibilityError(
            f"legacy MiLB replay artifact is invalid JSON: {path.name}"
        ) from exc
    if not isinstance(value, list):
        raise MiLBReplayCompatibilityError(
            f"legacy MiLB replay artifact has unsupported JSON shape: {path.name}"
        )
    return len(value)


def _authenticate_declared_artifacts(
    snapshot_dir: Path, platform_root: Path, manifest: Mapping[str, Any]
) -> int:
    artifacts = manifest.get("artifacts")
    if not isinstance(artifacts, list) or not artifacts:
        raise MiLBReplayCompatibilityError(
            "legacy MiLB replay manifest lacks declared artifacts"
        )
    seen: set[Path] = set()
    game_paths: list[Path] = []
    for artifact in artifacts:
        if not isinstance(artifact, Mapping):
            raise MiLBReplayCompatibilityError(
                "legacy MiLB replay manifest has an invalid artifact declaration"
            )
        declared = artifact.get("path")
        expected_sha = artifact.get("sha256")
        expected_rows = artifact.get("row_count")
        if (not isinstance(declared, str) or Path(declared).is_absolute()
                or not isinstance(expected_sha, str) or len(expected_sha) != 64
                or isinstance(expected_rows, bool) or not isinstance(expected_rows, int)
                or expected_rows < 0):
            raise MiLBReplayCompatibilityError(
                "legacy MiLB replay manifest has an invalid artifact binding"
            )
        target = (platform_root / declared).resolve()
        try:
            target.relative_to(platform_root)
        except ValueError as exc:
            raise MiLBReplayCompatibilityError(
                "legacy MiLB replay artifact escapes the immutable platform root"
            ) from exc
        if target.parent != snapshot_dir or not target.is_file() or target in seen:
            raise MiLBReplayCompatibilityError(
                "legacy MiLB replay artifact path is missing, duplicated, or unbound"
            )
        seen.add(target)
        if _sha256(target) != expected_sha:
            raise MiLBReplayCompatibilityError(
                f"legacy MiLB replay artifact hash differs: {target.name}"
            )
        if target.suffix == ".parquet":
            actual_rows = pq.ParquetFile(target).metadata.num_rows
        elif target.suffix == ".json":
            actual_rows = _json_row_count(target)
        else:
            raise MiLBReplayCompatibilityError(
                f"legacy MiLB replay artifact type is unsupported: {target.name}"
            )
        if actual_rows != expected_rows:
            raise MiLBReplayCompatibilityError(
                f"legacy MiLB replay artifact row count differs: {target.name}"
            )
        if artifact.get("table") == "game":
            game_paths.append(target)
    if game_paths != [snapshot_dir / "game.parquet"]:
        raise MiLBReplayCompatibilityError(
            "legacy MiLB replay manifest lacks one exact canonical game artifact"
        )
    return len(seen)


def _authenticate_legacy_profile(
    snapshot_dir: Path, manifest_value: Mapping[str, Any] | None
) -> AuthenticatedLegacyGameProfile:
    snapshot_dir = snapshot_dir.resolve()
    platform_root = _platform_root(snapshot_dir)
    manifest_path = snapshot_dir / "manifest.json"
    try:
        manifest_payload = manifest_path.read_bytes()
        parsed = json.loads(manifest_payload)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MiLBReplayCompatibilityError(
            "legacy MiLB replay manifest is absent or malformed"
        ) from exc
    if not isinstance(parsed, Mapping) or (
        manifest_value is not None and dict(manifest_value) != dict(parsed)
    ):
        raise MiLBReplayCompatibilityError(
            "legacy MiLB replay manifest differs from the authenticated consumer input"
        )
    snapshot_id = parsed.get("snapshot_id")
    manifest_sha = hashlib.sha256(manifest_payload).hexdigest()
    if (not isinstance(snapshot_id, str) or snapshot_dir.name != snapshot_id
            or PINNED_LEGACY_MANIFEST_SHA256S.get(snapshot_id) != manifest_sha):
        raise MiLBReplayCompatibilityError(
            "legacy MiLB replay manifest is not independently pinned"
        )
    if (parsed.get("schema_version") != "1.0.0"
            or parsed.get("provenance") != "real"
            or parsed.get("source_id") != "mlb_statsapi"):
        raise MiLBReplayCompatibilityError(
            "legacy MiLB replay manifest has unsupported identity or provenance"
        )
    artifact_count = _authenticate_declared_artifacts(
        snapshot_dir, platform_root, parsed
    )
    return AuthenticatedLegacyGameProfile(
        profile_id=LEGACY_ORDINARY_FINAL_PROFILE,
        snapshot_id=snapshot_id,
        manifest_sha256=manifest_sha,
        schema_sha256=LEGACY_GAME_SCHEMA_SHA256,
        artifact_count=artifact_count,
    )


def project_legacy_ordinary_final_game_rows(
    *,
    snapshot_dir: Path,
    canonical_schema: pa.Schema,
    canonical_rows: Sequence[Mapping[str, Any]],
    replayed_rows: Sequence[Mapping[str, Any]],
    manifest: Mapping[str, Any] | None = None,
) -> LegacyGameProjection | None:
    """Project the result triplet only for one authenticated legacy profile.

    ``None`` means both sides use the exact current schema and consumers should
    perform their normal strict comparison.  Every other schema delta raises.
    """
    canonical_fields = _row_fields(canonical_rows, "canonical")
    replayed_fields = _row_fields(replayed_rows, "normalized")
    current_names = tuple(name for name, _kind, _nullable in CURRENT_GAME_SCHEMA)
    current_fields = frozenset(name for name, _kind, _nullable in CURRENT_GAME_SCHEMA)
    legacy_fields = frozenset(name for name, _kind, _nullable in LEGACY_GAME_SCHEMA)

    # Current Parquet written from a bounded batch can infer ``null`` for an
    # all-null optional string.  Preserve the existing current-schema behavior:
    # exact field identity plus the consumer's strict value comparison.  Type,
    # nullability and metadata are pinned only for the exceptional legacy path.
    if tuple(canonical_schema.names) == current_names:
        if canonical_fields != current_fields or replayed_fields != current_fields:
            raise MiLBReplayCompatibilityError(
                "unsupported current MiLB game replay row schema"
            )
        return None
    signature = _schema_signature(canonical_schema)
    if signature != LEGACY_GAME_SCHEMA:
        raise MiLBReplayCompatibilityError(
            "unsupported MiLB game replay schema"
        )
    if canonical_fields != legacy_fields or replayed_fields != current_fields:
        raise MiLBReplayCompatibilityError(
            "unsupported legacy MiLB game replay schema delta"
        )

    profile = _authenticate_legacy_profile(snapshot_dir, manifest)
    for canonical in canonical_rows:
        if (canonical.get("completion_status") != "terminal_final"
                or canonical.get("is_complete") is not True
                or canonical.get("is_partial") is not False
                or canonical.get("is_no_play") is not False):
            raise MiLBReplayCompatibilityError(
                "legacy MiLB game replay is not an ordinary terminal final"
            )
    for replayed in replayed_rows:
        if any(replayed.get(field) != expected
               for field, expected in ORDINARY_FINAL_RESULT_SEMANTICS.items()):
            raise MiLBReplayCompatibilityError(
                "legacy MiLB game replay has unsupported result semantics"
            )
    projected = tuple(
        {key: value for key, value in row.items() if key not in RESULT_SEMANTICS_FIELDS}
        for row in replayed_rows
    )
    return LegacyGameProjection(rows=projected, profile=profile)


__all__ = [
    "AuthenticatedLegacyGameProfile",
    "CURRENT_GAME_SCHEMA",
    "LEGACY_GAME_SCHEMA",
    "LEGACY_GAME_SCHEMA_SHA256",
    "LEGACY_ORDINARY_FINAL_PROFILE",
    "LegacyGameProjection",
    "MiLBReplayCompatibilityError",
    "ORDINARY_FINAL_RESULT_SEMANTICS",
    "PINNED_LEGACY_MANIFEST_SHA256S",
    "RESULT_SEMANTICS_FIELDS",
    "milb_normalizer_sha256",
    "project_legacy_ordinary_final_game_rows",
    "replay_compatibility_sha256",
]
