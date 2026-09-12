"""Collect bounded MiLB completion feeds with immutable restart evidence.

The default mode is a read-only plan.  ``--run`` is the only mode that can
perform a network request; ``--offline`` consumes explicitly named immutable
raw sidecars.  Neither a successful source index nor a receipt is a training
readiness claim.
"""

from __future__ import annotations

import argparse
import base64
from dataclasses import asdict, dataclass
from datetime import date, datetime
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from typing import Any, Callable, Mapping, Sequence
from urllib.parse import parse_qs, urlparse

import pyarrow.parquet as pq


REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from baseball_core.milb_replay_compatibility import (  # noqa: E402
    CURRENT_GAME_SCHEMA,
    LEGACY_GAME_SCHEMA,
    PINNED_LEGACY_MANIFEST_SHA256S,
    _authenticate_legacy_profile,
)
from baseball_core.storage import ImmutableRawStore, RawArtifact, WriterLock  # noqa: E402
from baseball_core.transport import (  # noqa: E402
    EndpointNotAdmittedError,
    FetchResult,
    OfflineError,
    PolicyTransport,
    SourcePolicies,
    TransportError,
)
from baseball_forecast.chronology import (  # noqa: E402
    _reconcile_feed,
    _terminal_detail,
    resolve_milb_feature_chronology,
)
from milb_engine.statsapi_milb import schedule_games  # noqa: E402


DEFAULT_ROOT = REPO / "var/mlb-platform"
SOURCE_ID = "mlb_statsapi"
FEED_ENDPOINT = "game_feed_boxscore"
SOURCE_INDEX_SCHEMA = "milb_feature_chronology_sources_v1"
PLAN_SCHEMA = "milb_completion_history_plan_v1"
ATTEMPT_SCHEMA = "milb_completion_history_attempt_v2"
ACQUISITION_SCHEMA = "milb_completion_history_acquisition_v1"
CHECKPOINT_SCHEMA = "milb_completion_history_checkpoint_v1"
RECEIPT_SCHEMA = "milb_completion_history_receipt_v1"
ADMITTED_SPORTS = frozenset({11, 12, 13, 14, 15, 16})
REGULAR_GAME_TYPE = "R"
REQUIRED_TABLES = (
    "team",
    "game",
    "team_game",
    "player_game_batting",
    "player_game_pitching",
)
RAW_FIELDS = tuple(RawArtifact.__dataclass_fields__)
_DIGEST = re.compile(r"^[0-9a-f]{64}$")
SUCCESS_VALIDATION_FIELDS = frozenset(
    {
        "production_consumer",
        "chronology_result_sha256",
        "resolution",
        "eligibility_at",
        "terminal_play_end_at",
        "has_nonmonotone_play_end_times",
        "legacy_compatibility_manifest_sha256",
    }
)

IMPLEMENTATION_FILES = {
    "collector": "scripts/acquire_milb_completion_history.py",
    "source_policy": "config/sources.yaml",
    "storage": "src/baseball_core/storage.py",
    "transport": "src/baseball_core/transport.py",
    "normalizer": "src/milb_engine/statsapi_milb.py",
    "chronology": "src/baseball_forecast/chronology.py",
    "replay_compatibility": "src/baseball_core/milb_replay_compatibility.py",
}


class CompletionEvidenceError(ValueError):
    """A response is preserved as a typed completion-evidence gap."""

    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason


class OfflineCacheAuthenticationError(TransportError):
    """Reject an unauthenticated offline input without advancing history."""

    reason = "offline_cache_authentication_failed"
    retryable = True

    def __init__(
        self,
        *,
        game_pk: int,
        cache_metadata: str,
        previous_checkpoint: Mapping[str, Any] | None,
    ):
        self.game_pk = game_pk
        self.cache_metadata = cache_metadata
        self.previous_checkpoint = (
            dict(previous_checkpoint) if previous_checkpoint is not None else None
        )
        checkpoint = (
            f"path={previous_checkpoint['path']},sha256={previous_checkpoint['sha256']}"
            if previous_checkpoint is not None
            else "none"
        )
        super().__init__(
            f"{self.reason}: game_pk={game_pk} cache_metadata={cache_metadata} "
            f"retryable=true preserved_checkpoint={checkpoint}; no attempt or checkpoint "
            "was published; correct the explicit cache binding and retry"
        )


@dataclass(frozen=True)
class AuthenticatedSnapshot:
    root: Path
    snapshot_dir: Path
    manifest_path: Path
    manifest_sha256: str
    snapshot_id: str
    schema_profile: str
    season: int
    sport_ids: tuple[int, ...]
    selections: tuple[dict[str, Any], ...]
    excluded_no_performance: tuple[dict[str, Any], ...]
    gaps: tuple[dict[str, Any], ...]

    @property
    def manifest_binding(self) -> dict[str, str]:
        return {
            "path": str(self.manifest_path.relative_to(self.root)),
            "sha256": self.manifest_sha256,
        }


@dataclass(frozen=True)
class _ValidatedState:
    """One complete logical checkpoint state, replaced rather than mutated."""

    sources: dict[int, dict[str, Any]]
    source_index: dict[str, Any] | None
    consumer_validation: dict[str, Any] | None


def _validated_state(
    sources: Mapping[int, Mapping[str, Any]],
    source_index: Mapping[str, Any] | None,
    consumer_validation: Mapping[str, Any] | None,
) -> _ValidatedState:
    return _ValidatedState(
        sources={
            int(game_pk): {
                "artifact": dict(source["artifact"]),
                "request_scope": dict(source["request_scope"]),
            }
            for game_pk, source in sources.items()
        },
        source_index=dict(source_index) if source_index is not None else None,
        consumer_validation=(
            dict(consumer_validation) if consumer_validation is not None else None
        ),
    )


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical_bytes(value: object) -> bytes:
    return (
        json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
        + "\n"
    ).encode()


def pretty_bytes(value: object) -> bytes:
    return (
        json.dumps(
            value,
            sort_keys=True,
            indent=2,
            ensure_ascii=False,
            allow_nan=False,
        )
        + "\n"
    ).encode()


def _require_digest(value: object, label: str) -> str:
    if not isinstance(value, str) or _DIGEST.fullmatch(value) is None:
        raise ValueError(f"{label} must be an explicit lowercase SHA256")
    return value


def _inside(root: Path, value: str | Path, label: str, *, strict: bool = True) -> Path:
    root = root.resolve(strict=True)
    candidate = Path(value)
    if not candidate.is_absolute():
        candidate = root / candidate
    resolved = candidate.resolve(strict=strict)
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"{label} escapes the platform root") from exc
    return resolved


def _positive_int(value: object, label: str) -> int:
    if type(value) is not int or value < 1:
        raise ValueError(f"{label} must be a positive integer")
    return value


def _json_object(payload: bytes, label: str) -> Mapping[str, Any]:
    try:
        value = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{label} is not valid JSON") from exc
    if not isinstance(value, Mapping):
        raise ValueError(f"{label} must be a JSON object")
    return value


def write_immutable(path: Path, data: bytes) -> None:
    """Create one durable immutable file, rejecting same-name divergence."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_bytes() != data:
            raise ValueError(f"immutable collision: {path}")
        return
    descriptor, temporary_name = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temporary, path)
        except FileExistsError:
            if path.read_bytes() != data:
                raise ValueError(f"immutable collision: {path}")
        directory_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        temporary.unlink(missing_ok=True)


def _write_content_addressed(root: Path, directory: str, value: object) -> dict[str, str]:
    data = pretty_bytes(value)
    sha256 = digest(data)
    path = root / directory / f"{sha256}.json"
    write_immutable(path, data)
    return {"path": str(path.relative_to(root)), "sha256": sha256}


def _binding_bytes(root: Path, binding: Mapping[str, Any], label: str) -> tuple[Path, bytes]:
    if set(binding) != {"path", "sha256"}:
        raise ValueError(f"{label} binding is malformed")
    expected = _require_digest(binding.get("sha256"), f"{label} SHA256")
    path = _inside(root, str(binding.get("path", "")), label)
    payload = path.read_bytes()
    if digest(payload) != expected:
        raise ValueError(f"{label} hash differs")
    if path.stem != expected:
        raise ValueError(f"{label} is not content-addressed immutable evidence")
    return path, payload


def _artifact_row_count(path: Path) -> int:
    if path.suffix == ".parquet":
        return pq.ParquetFile(path).metadata.num_rows
    if path.suffix == ".json":
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"canonical artifact is invalid JSON: {path.name}") from exc
        if not isinstance(value, list):
            raise ValueError(f"canonical JSON artifact is not a row array: {path.name}")
        return len(value)
    raise ValueError(f"canonical artifact type is unsupported: {path.name}")


def _authenticate_artifacts(
    root: Path, snapshot_dir: Path, manifest: Mapping[str, Any]
) -> dict[str, Path]:
    artifacts = manifest.get("artifacts")
    if not isinstance(artifacts, list) or not artifacts:
        raise ValueError("canonical manifest lacks declared artifacts")
    seen: set[Path] = set()
    tables: dict[str, Path] = {}
    for item in artifacts:
        if not isinstance(item, Mapping):
            raise ValueError("canonical manifest artifact binding is malformed")
        declared = item.get("path")
        expected_sha = item.get("sha256")
        expected_rows = item.get("row_count")
        if (
            not isinstance(declared, str)
            or Path(declared).is_absolute()
            or _DIGEST.fullmatch(str(expected_sha)) is None
            or isinstance(expected_rows, bool)
            or not isinstance(expected_rows, int)
            or expected_rows < 0
        ):
            raise ValueError("canonical manifest artifact binding is malformed")
        target = _inside(root, declared, "canonical artifact")
        if target.parent != snapshot_dir or target in seen:
            raise ValueError("canonical artifact is duplicated or outside its snapshot")
        seen.add(target)
        if digest(target.read_bytes()) != expected_sha:
            raise ValueError(f"canonical artifact hash differs: {target.name}")
        if _artifact_row_count(target) != expected_rows:
            raise ValueError(f"canonical artifact row count differs: {target.name}")
        table = item.get("table")
        if table is not None:
            if not isinstance(table, str) or table in tables:
                raise ValueError("canonical manifest has a duplicate table artifact")
            tables[table] = target
            counts = manifest.get("counts")
            if isinstance(counts, Mapping) and counts.get(table) != expected_rows:
                raise ValueError(f"canonical manifest count differs for {table}")
    if any(table not in tables for table in REQUIRED_TABLES):
        raise ValueError("canonical manifest lacks a required game-backed artifact")
    if tables["game"] != snapshot_dir / "game.parquet":
        raise ValueError("canonical manifest lacks the exact game artifact")
    return tables


def _verified_raw(
    root: Path, store: ImmutableRawStore, lineage: Mapping[str, Any]
) -> tuple[RawArtifact, bytes]:
    metadata_path = lineage.get("metadata_path")
    if not isinstance(metadata_path, str) or Path(metadata_path).is_absolute():
        raise ValueError("canonical raw lineage path is not root-relative")
    _inside(root, metadata_path, "canonical raw lineage")
    artifact = store.load(metadata_path)
    declared = {field: lineage.get(field) for field in RAW_FIELDS}
    if declared != asdict(artifact):
        raise ValueError("canonical raw lineage differs from its immutable sidecar")
    return artifact, store.read(artifact)


def _validate_scope_hash(manifest: Mapping[str, Any]) -> None:
    scope = manifest.get("request_scope")
    if not isinstance(scope, Mapping):
        raise ValueError("canonical manifest lacks request scope")
    identity_inputs = scope.get("identity_inputs", [])
    if not isinstance(identity_inputs, list) or any(
        not isinstance(row, Mapping) for row in identity_inputs
    ):
        raise ValueError("canonical manifest identity-input scope is malformed")
    canonical_scope = {
        **dict(scope),
        "identity_inputs": [
            {key: value for key, value in row.items() if key != "path"}
            for row in identity_inputs
        ],
    }
    expected = _require_digest(manifest.get("scope_sha256"), "canonical scope SHA256")
    if digest(canonical_bytes(canonical_scope)) != expected:
        raise ValueError("canonical manifest request scope hash differs")


def _scope_season_sports(manifest: Mapping[str, Any]) -> tuple[int, tuple[int, ...]]:
    scope = manifest.get("request_scope")
    if not isinstance(scope, Mapping):
        raise ValueError("canonical manifest lacks request scope")
    seasons = scope.get("seasons")
    sports = scope.get("sport_ids")
    if (
        not isinstance(seasons, list)
        or len(seasons) != 1
        or type(seasons[0]) is not int
        or not 2010 <= seasons[0] <= 2025
    ):
        raise ValueError("canonical manifest must bind one admitted MiLB season")
    season = seasons[0]
    if (
        not isinstance(sports, list)
        or not sports
        or any(type(value) is not int for value in sports)
        or len(sports) != len(set(sports))
        or not set(sports).issubset(ADMITTED_SPORTS)
        or (season > 2020 and 15 in sports)
    ):
        raise ValueError("canonical manifest has a wrong or duplicate MiLB sport scope")
    return season, tuple(sorted(sports))


def _validate_source_url(
    artifact: RawArtifact,
    kind: str,
    scope: Mapping[str, Any],
) -> None:
    parsed = urlparse(artifact.request_url)
    if (
        artifact.source_id != SOURCE_ID
        or parsed.scheme != "https"
        or parsed.netloc != "statsapi.mlb.com"
        or parsed.username is not None
        or parsed.password is not None
        or parsed.port not in {None, 443}
    ):
        raise ValueError("canonical raw lineage is outside the admitted source")
    query = parse_qs(parsed.query, keep_blank_values=True)
    if kind == "schedule":
        expected = {
            "sportId": [str(scope["sport_id"])],
            "startDate": [str(scope["start_date"])],
            "endDate": [str(scope["end_date"])],
            "gameType": ["R,F,D,L,W"],
        }
        if parsed.path != "/api/v1/schedule" or query != expected:
            raise ValueError("canonical schedule URL differs from its request scope")
    elif kind == "boxscore":
        expected_path = f"/api/v1/game/{scope['game_pk']}/boxscore"
        if parsed.path != expected_path or query:
            raise ValueError("canonical boxscore URL differs from its request scope")
    elif kind == "teams":
        if (
            parsed.path != "/api/v1/teams"
            or query.get("sportId") != [str(scope["sport_id"])]
            or query.get("season") != [str(scope["season"])]
            or set(query) - {"sportId", "season", "hydrate"}
        ):
            raise ValueError("canonical teams URL differs from its request scope")
    elif kind == "roster":
        expected_path = f"/api/v1/teams/{scope['source_team_id']}/roster"
        if (
            parsed.path != expected_path
            or query.get("season") != [str(scope["season"])]
            or set(query) - {"season", "rosterType", "hydrate"}
        ):
            raise ValueError("canonical roster URL differs from its request scope")


def _authenticate_lineages(
    root: Path,
    manifest: Mapping[str, Any],
    *,
    season: int,
    sport_ids: tuple[int, ...],
) -> tuple[
    dict[str, list[dict[str, Any]]],
    dict[str, tuple[RawArtifact, bytes, Mapping[str, Any]]],
]:
    lineages = manifest.get("source_lineages")
    if not isinstance(lineages, list) or not lineages:
        raise ValueError("canonical manifest lacks real raw source lineages")
    expected_lineage_sha = _require_digest(
        manifest.get("source_lineage_sha256"), "canonical source-lineage SHA256"
    )
    if digest(canonical_bytes(lineages)) != expected_lineage_sha:
        raise ValueError("canonical source-lineage hash differs")
    store = ImmutableRawStore(root)
    seen: set[str] = set()
    schedules: dict[str, list[dict[str, Any]]] = {}
    boxscores: dict[str, tuple[RawArtifact, bytes, Mapping[str, Any]]] = {}
    for lineage in lineages:
        if not isinstance(lineage, Mapping):
            raise ValueError("canonical raw lineage is malformed")
        metadata_path = lineage.get("metadata_path")
        if not isinstance(metadata_path, str) or metadata_path in seen:
            raise ValueError("canonical raw lineage is duplicated or unbound")
        seen.add(metadata_path)
        kind = lineage.get("kind")
        scope = lineage.get("request_scope")
        if kind not in {"schedule", "boxscore", "teams", "roster"} or not isinstance(
            scope, Mapping
        ):
            raise ValueError("canonical raw lineage has unsupported request scope")
        if scope.get("kind") != kind:
            raise ValueError("canonical raw lineage kind differs from request scope")
        artifact, payload = _verified_raw(root, store, lineage)
        if kind in {"schedule", "teams", "roster"}:
            if scope.get("season") != season:
                raise ValueError("canonical raw lineage has a wrong season scope")
        if kind in {"schedule", "teams"}:
            sport_id = scope.get("sport_id")
            if type(sport_id) is not int or sport_id not in sport_ids:
                raise ValueError("canonical raw lineage has a wrong sport scope")
        if kind == "boxscore":
            _positive_int(scope.get("game_pk"), "canonical boxscore game identity")
        if kind == "roster":
            _positive_int(scope.get("source_team_id"), "canonical roster team identity")
        _validate_source_url(artifact, str(kind), scope)
        if kind == "schedule":
            try:
                start = date.fromisoformat(str(scope.get("start_date")))
                end = date.fromisoformat(str(scope.get("end_date")))
            except ValueError as exc:
                raise ValueError("canonical schedule scope has an invalid date") from exc
            if start > end or start.year != season or end.year != season:
                raise ValueError("canonical schedule scope is outside its season")
            rows = schedule_games(
                payload,
                expected_start=start,
                expected_end=end,
                sport_id=int(scope["sport_id"]),
            )
            for row in rows:
                game_pk = _positive_int(row.get("gamePk"), "canonical schedule game identity")
                if str(row.get("season")) != str(season):
                    raise ValueError("canonical schedule row has a wrong season")
                if not isinstance(row.get("gameType"), str) or not row.get("gameType"):
                    raise ValueError("canonical schedule row lacks a game type")
                try:
                    date.fromisoformat(str(row.get("officialDate")))
                except ValueError as exc:
                    raise ValueError("canonical schedule row lacks an official date") from exc
                sport = row.get("sport") if isinstance(row.get("sport"), Mapping) else {}
                if sport.get("id", scope["sport_id"]) != scope["sport_id"]:
                    raise ValueError("canonical schedule row has a wrong sport")
                sides = row.get("teams") if isinstance(row.get("teams"), Mapping) else {}
                source_sides: dict[str, int] = {}
                for side in ("away", "home"):
                    side_value = sides.get(side) if isinstance(sides.get(side), Mapping) else {}
                    team = (
                        side_value.get("team")
                        if isinstance(side_value.get("team"), Mapping)
                        else {}
                    )
                    source_sides[side] = _positive_int(
                        team.get("id"), f"canonical schedule {side} team identity"
                    )
                row_value = dict(row)
                schedules.setdefault(str(game_pk), []).append(
                    {
                        "row": row_value,
                        "sport_id": int(scope["sport_id"]),
                        "source_sides": source_sides,
                        "row_sha256": digest(canonical_bytes(row_value)),
                        "payload_sha256": artifact.payload_sha256,
                    }
                )
        elif kind == "boxscore":
            game_key = str(scope["game_pk"])
            if game_key in boxscores:
                raise ValueError("canonical boxscore game identity is ambiguous")
            _json_object(payload, "canonical boxscore response")
            boxscores[game_key] = (artifact, payload, scope)
    if not schedules:
        raise ValueError("canonical manifest lacks schedule lineage")
    return schedules, boxscores


def _schema_profile(
    snapshot_dir: Path,
    manifest: Mapping[str, Any],
    manifest_sha256: str,
    game_path: Path,
) -> str:
    schema = pq.read_schema(game_path)
    names = tuple(schema.names)
    current_names = tuple(name for name, _kind, _nullable in CURRENT_GAME_SCHEMA)
    legacy_signature = tuple(
        (field.name, str(field.type), field.nullable) for field in schema
    )
    if names == current_names:
        return "current_game_schema"
    if legacy_signature == LEGACY_GAME_SCHEMA:
        snapshot_id = snapshot_dir.name
        if PINNED_LEGACY_MANIFEST_SHA256S.get(snapshot_id) != manifest_sha256:
            raise ValueError("legacy canonical snapshot is not one of the three explicit pins")
        # Reuse the production compatibility authenticator rather than creating
        # a generic legacy exception in this collector.
        _authenticate_legacy_profile(snapshot_dir, manifest)
        return "pinned_legacy_ordinary_final_v1"
    raise ValueError("canonical game artifact has an unsupported schema")


def _team_index(team_path: Path, season: int, sport_ids: tuple[int, ...]) -> dict[str, str]:
    result: dict[str, str] = {}
    for row in pq.read_table(team_path).to_pylist():
        if row.get("season") != season or row.get("sport_id") not in sport_ids:
            raise ValueError("canonical team artifact has a wrong season or sport")
        source_id = str(row.get("source_team_id") or "")
        team_id = str(row.get("team_id") or "")
        if not source_id.isdigit() or int(source_id) < 1 or not team_id:
            raise ValueError("canonical team artifact lacks source identity")
        if source_id in result and result[source_id] != team_id:
            raise ValueError("canonical team source identity is ambiguous")
        result[source_id] = team_id
    if not result:
        raise ValueError("canonical team artifact is empty")
    return result


def _performance_game_ids(tables: Mapping[str, Path]) -> tuple[set[str], set[str]]:
    team_games = {
        str(row.get("game_id"))
        for row in pq.read_table(tables["team_game"]).to_pylist()
        if row.get("game_id") is not None
    }
    player_games: set[str] = set()
    for table in ("player_game_batting", "player_game_pitching"):
        player_games.update(
            str(row.get("game_id"))
            for row in pq.read_table(tables[table]).to_pylist()
            if row.get("game_id") is not None
        )
    return team_games, player_games


def _source_sport_identity(
    variants: Sequence[Mapping[str, Any]],
    canonical_game: Mapping[str, Any],
    team_index: Mapping[str, str],
) -> tuple[int, tuple[str, ...], tuple[str, ...], dict[str, int]]:
    identities: set[tuple[object, ...]] = set()
    for variant in variants:
        row = variant["row"]
        sides = variant["source_sides"]
        identities.add(
            (
                str(row.get("season")),
                str(row.get("officialDate")),
                row.get("gameType"),
                variant["sport_id"],
                sides["away"],
                sides["home"],
            )
        )
    if len(identities) != 1:
        raise ValueError("canonical game has ambiguous schedule identity")
    source_season, official_date, game_type, sport_id, away, home = next(iter(identities))
    if (
        source_season != str(canonical_game.get("season"))
        or official_date != str(canonical_game.get("official_date"))
        or game_type != canonical_game.get("game_type")
    ):
        raise ValueError("canonical game identity differs from raw schedule")
    try:
        canonical_sides = {"away": team_index[str(away)], "home": team_index[str(home)]}
    except KeyError as exc:
        raise ValueError("canonical schedule team is absent from canonical identity") from exc
    if canonical_sides != {
        "away": str(canonical_game.get("away_team_id")),
        "home": str(canonical_game.get("home_team_id")),
    }:
        raise ValueError("canonical game team identity differs from raw schedule")
    return (
        int(sport_id),
        tuple(sorted({str(row["row_sha256"]) for row in variants})),
        tuple(sorted({str(row["payload_sha256"]) for row in variants})),
        {"away": int(away), "home": int(home)},
    )


def _public_selection(value: Mapping[str, Any]) -> dict[str, Any]:
    return {key: item for key, item in value.items() if not key.startswith("_")}


def authenticate_snapshot(
    root: Path,
    manifest_path: str | Path,
    expected_manifest_sha256: str,
) -> AuthenticatedSnapshot:
    """Authenticate one explicit canonical snapshot before planning any request."""
    root = root.resolve(strict=True)
    expected_manifest_sha256 = _require_digest(
        expected_manifest_sha256, "canonical manifest SHA256"
    )
    path = _inside(root, manifest_path, "canonical manifest")
    if path.name != "manifest.json" or path.parent.parent.name != "snapshots" or path.parent.parent.parent.name != "milb":
        raise ValueError("canonical manifest is outside the exact MiLB snapshot layout")
    payload = path.read_bytes()
    if digest(payload) != expected_manifest_sha256:
        raise ValueError("canonical manifest differs from its independently supplied pin")
    manifest = _json_object(payload, "canonical manifest")
    snapshot_dir = path.parent
    snapshot_id = manifest.get("snapshot_id")
    if (
        manifest.get("schema_version") != "1.0.0"
        or manifest.get("provenance") != "real"
        or manifest.get("source_id") != SOURCE_ID
        or manifest.get("source_vintage") != "retrospective_archived_retrieval"
        or not isinstance(snapshot_id, str)
        or snapshot_id != snapshot_dir.name
    ):
        raise ValueError("canonical manifest has unsupported source identity or provenance")
    _validate_scope_hash(manifest)
    season, sport_ids = _scope_season_sports(manifest)
    tables = _authenticate_artifacts(root, snapshot_dir, manifest)
    profile = _schema_profile(
        snapshot_dir, manifest, expected_manifest_sha256, tables["game"]
    )
    schedules, boxscores = _authenticate_lineages(
        root, manifest, season=season, sport_ids=sport_ids
    )
    teams = _team_index(tables["team"], season, sport_ids)
    team_game_ids, player_game_ids = _performance_game_ids(tables)
    games = pq.read_table(tables["game"]).to_pylist()
    if len(games) != len({str(row.get("source_game_id")) for row in games}) or len(games) != len(
        {str(row.get("game_id")) for row in games}
    ):
        raise ValueError("canonical game identity is duplicated")

    selections: list[dict[str, Any]] = []
    exclusions: list[dict[str, Any]] = []
    gaps: list[dict[str, Any]] = []
    for canonical_game in games:
        if canonical_game.get("source_id") != SOURCE_ID:
            raise ValueError("canonical game has a wrong source")
        game_pk = _positive_int(
            int(str(canonical_game.get("source_game_id")))
            if str(canonical_game.get("source_game_id", "")).isdigit()
            else None,
            "canonical game identity",
        )
        if canonical_game.get("season") != season:
            raise ValueError("canonical game has a wrong season")
        game_id = str(canonical_game.get("game_id") or "")
        if not game_id:
            raise ValueError("canonical game lacks internal identity")
        variants = schedules.get(str(game_pk))
        if not variants:
            raise ValueError("canonical game is absent from authenticated schedule lineage")
        sport_id, schedule_rows, schedule_payloads, source_sides = _source_sport_identity(
            variants, canonical_game, teams
        )
        raw_artifact = canonical_game.get("raw_artifact")
        if not isinstance(raw_artifact, str) or Path(raw_artifact).is_absolute():
            raise ValueError("canonical game lacks a root-relative raw boxscore binding")
        boxscore = boxscores.get(str(game_pk))
        if boxscore is None or boxscore[0].metadata_path != raw_artifact:
            raise ValueError("canonical game raw boxscore scope differs")
        base = {
            "game_pk": game_pk,
            "source_game_id": str(game_pk),
            "game_id": game_id,
            "season": season,
            "sport_id": sport_id,
            "game_type": canonical_game.get("game_type"),
            "official_date": str(canonical_game.get("official_date")),
            "snapshot_id": snapshot_id,
            "canonical_game_sha256": digest(canonical_bytes(canonical_game)),
            "canonical_boxscore": {
                "metadata_path": boxscore[0].metadata_path,
                "payload_sha256": boxscore[0].payload_sha256,
            },
            "schedule_row_sha256s": list(schedule_rows),
            "schedule_payload_sha256s": list(schedule_payloads),
            "source_team_ids": source_sides,
            "feed_url": f"https://statsapi.mlb.com/api/v1.1/game/{game_pk}/feed/live",
            "nonregular_game": canonical_game.get("game_type") != REGULAR_GAME_TYPE,
        }
        no_play = canonical_game.get("is_no_play") is True
        if no_play:
            # Empty team shells are valid; even all-zero player observations
            # assert performance/participation and cannot be silently excluded.
            team_rows = [row for row in pq.read_table(tables["team_game"]).to_pylist()
                         if str(row.get("game_id")) == game_id]
            team_identity = {"game_id", "team_id", "organization_id", "season",
                             "level_id", "side", "raw_artifact", "outcome_complete"}
            team_performance = any(
                row.get("outcome_complete") is not False
                or any(value not in (None, 0) for key, value in row.items() if key not in team_identity)
                for row in team_rows
            )
            consistent = (
                canonical_game.get("completion_status") == "not_played"
                and canonical_game.get("is_complete") is False
                and canonical_game.get("is_partial") is False
                and game_id not in player_game_ids
                and not team_performance
            )
            if profile == "current_game_schema":
                consistent = consistent and (
                    canonical_game.get("performance_status") == "not_played"
                    and canonical_game.get("official_result_basis") is None
                    and canonical_game.get("official_result_reason") is None
                )
            if not consistent:
                gaps.append({
                    **base,
                    "reason": "contradictory_no_play_performance_or_result",
                    "completion_status": canonical_game.get("completion_status"),
                    "performance_status": canonical_game.get("performance_status"),
                    "official_result_basis": canonical_game.get("official_result_basis"),
                    "has_player_performance": game_id in player_game_ids,
                    "has_team_performance": team_performance,
                })
                continue
            exclusions.append(
                {
                    **base,
                    "reason": "canonical_no_performance_game",
                    "completion_status": canonical_game.get("completion_status"),
                }
            )
            continue
        if profile == "current_game_schema":
            supported_result = (
                canonical_game.get("completion_status") == "terminal_final"
                and canonical_game.get("performance_status") == "completed_on_field"
                and canonical_game.get("official_result_basis") == "on_field"
                and canonical_game.get("official_result_reason") is None
                and canonical_game.get("is_complete") is True
                and canonical_game.get("is_partial") is False
                and canonical_game.get("is_no_play") is False
            )
        else:
            supported_result = (
                canonical_game.get("completion_status") == "terminal_final"
                and canonical_game.get("is_complete") is True
                and canonical_game.get("is_partial") is False
                and canonical_game.get("is_no_play") is False
            )
        if (
            not supported_result
            or game_id not in team_game_ids
            or game_id not in player_game_ids
        ):
            gaps.append(
                {
                    **base,
                    "reason": "unsupported_performance_or_result_type",
                    "completion_status": canonical_game.get("completion_status"),
                    "performance_status": canonical_game.get("performance_status"),
                    "official_result_basis": canonical_game.get("official_result_basis"),
                    "has_team_performance": game_id in team_game_ids,
                    "has_player_performance": game_id in player_game_ids,
                }
            )
            continue
        selections.append(
            {
                **base,
                "_canonical_game": dict(canonical_game),
                "_snapshot_dir": snapshot_dir,
                "_schedule_variants": tuple(variant["row"] for variant in variants),
            }
        )

    selections.sort(key=lambda row: (row["official_date"], row["game_pk"]))
    exclusions.sort(key=lambda row: (row["official_date"], row["game_pk"]))
    gaps.sort(key=lambda row: (row["official_date"], row["game_pk"]))
    return AuthenticatedSnapshot(
        root=root,
        snapshot_dir=snapshot_dir,
        manifest_path=path,
        manifest_sha256=expected_manifest_sha256,
        snapshot_id=str(snapshot_id),
        schema_profile=profile,
        season=season,
        sport_ids=sport_ids,
        selections=tuple(selections),
        excluded_no_performance=tuple(exclusions),
        gaps=tuple(gaps),
    )


def _implementation_state() -> dict[str, dict[str, str]]:
    result: dict[str, dict[str, str]] = {}
    for label, relative in IMPLEMENTATION_FILES.items():
        path = REPO / relative
        result[label] = {"repository_path": relative, "sha256": digest(path.read_bytes())}
    return result


def _archive_implementation(
    root: Path, state: Mapping[str, Mapping[str, str]]
) -> dict[str, dict[str, str]]:
    archived: dict[str, dict[str, str]] = {}
    for label, value in state.items():
        relative = value["repository_path"]
        source = REPO / relative
        payload = source.read_bytes()
        sha256 = digest(payload)
        if sha256 != value["sha256"]:
            raise ValueError("implementation changed after authenticated planning")
        suffix = source.suffix or ".bin"
        target = root / "training/chronology/source-code" / f"{sha256}{suffix}"
        write_immutable(target, payload)
        archived[label] = {
            "repository_path": relative,
            "path": str(target.relative_to(root)),
            "sha256": sha256,
        }
    return archived


def _validate_implementation_bindings(
    root: Path,
    bindings: Mapping[str, Any],
    expected_state: Mapping[str, Mapping[str, str]],
) -> None:
    if set(bindings) != set(expected_state):
        raise ValueError("checkpoint implementation binding set differs")
    for label, expected in expected_state.items():
        value = bindings.get(label)
        if not isinstance(value, Mapping) or set(value) != {
            "repository_path",
            "path",
            "sha256",
        }:
            raise ValueError("checkpoint implementation binding is malformed")
        if (
            value.get("repository_path") != expected["repository_path"]
            or value.get("sha256") != expected["sha256"]
        ):
            raise ValueError("checkpoint code or policy state differs")
        archive = _inside(root, str(value.get("path", "")), "implementation archive")
        if digest(archive.read_bytes()) != value["sha256"]:
            raise ValueError("checkpoint implementation archive hash differs")


def _source_entry_game_pk(source: Mapping[str, Any]) -> int:
    if set(source) != {"artifact", "request_scope"}:
        raise ValueError("chronology source entry has unsupported fields")
    scope = source.get("request_scope")
    if not isinstance(scope, Mapping):
        raise ValueError("chronology source entry lacks request scope")
    if (
        scope.get("kind") != "live_feed_chronology"
        or type(scope.get("game_pk")) is not int
        or type(scope.get("season")) is not int
    ):
        raise ValueError("chronology source entry has invalid request scope")
    return int(scope["game_pk"])


def _read_source_index(
    root: Path,
    binding: Mapping[str, Any],
    *,
    require_content_addressed: bool = True,
) -> tuple[Path, dict[str, Any], dict[int, dict[str, Any]]]:
    if set(binding) != {"path", "sha256"}:
        raise ValueError("source index binding is malformed")
    expected = _require_digest(binding.get("sha256"), "source index SHA256")
    path = _inside(root, str(binding.get("path", "")), "source index")
    payload = path.read_bytes()
    if digest(payload) != expected:
        raise ValueError("source index hash differs")
    if require_content_addressed and path.stem != expected:
        raise ValueError("source index is not immutable content-addressed evidence")
    value = _json_object(payload, "source index")
    allowed = {
        "schema_version",
        "provenance",
        "source_vintage",
        "training_ready",
        "source_policy",
        "acquisition_code",
        "sources",
    }
    if set(value) != allowed or (
        value.get("schema_version") != SOURCE_INDEX_SCHEMA
        or value.get("provenance") != "real"
        or value.get("source_vintage") != "retrospective_archived_retrieval"
        or value.get("training_ready") is not False
    ):
        raise ValueError("source index has unsupported shape or provenance")
    sources = value.get("sources")
    if not isinstance(sources, list):
        raise ValueError("source index sources are malformed")
    by_game: dict[int, dict[str, Any]] = {}
    for raw in sources:
        if not isinstance(raw, Mapping):
            raise ValueError("source index source is malformed")
        if set(raw) != {"artifact", "request_scope"}:
            raise ValueError("source index source has unsupported fields")
        source = {
            "artifact": dict(raw.get("artifact", {})),
            "request_scope": dict(raw.get("request_scope", {})),
        }
        game_pk = _source_entry_game_pk(source)
        if game_pk in by_game:
            raise ValueError("source index repeats a game")
        by_game[game_pk] = source
    return path, dict(value), by_game


def _consumer_summary(chronology: Any) -> dict[str, Any]:
    resolutions: dict[str, int] = {}
    for game in chronology.games:
        resolutions[game.resolution] = resolutions.get(game.resolution, 0) + 1
    return {
        "schema_version": chronology.schema_version,
        "result_sha256": chronology.result_sha256,
        "game_count": len(chronology.games),
        "completion_payload_sha256s": list(chronology.completion_payload_sha256s),
        "resolution_counts": dict(sorted(resolutions.items())),
    }


def _validate_source_index_with_consumer(
    snapshot: AuthenticatedSnapshot,
    path: Path,
    sha256: str,
) -> dict[str, Any]:
    chronology = resolve_milb_feature_chronology(
        (snapshot.snapshot_dir,), source_indexes=((path, sha256),)
    )
    return _consumer_summary(chronology)


def _derive_success_validation(
    snapshot: AuthenticatedSnapshot,
    selection: Mapping[str, Any],
    source: Mapping[str, Any],
    *,
    source_index_path: Path,
    source_index_sha256: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Rebuild one success record from raw evidence and the public consumer."""
    chronology = resolve_milb_feature_chronology(
        (snapshot.snapshot_dir,),
        source_indexes=((source_index_path, source_index_sha256),),
    )
    summary = _consumer_summary(chronology)
    game_pk = int(selection["game_pk"])
    expected_scope = {
        "game_pk": game_pk,
        "kind": "live_feed_chronology",
        "season": selection["season"],
    }
    artifact_value = source.get("artifact")
    if (
        set(source) != {"artifact", "request_scope"}
        or source.get("request_scope") != expected_scope
        or not isinstance(artifact_value, Mapping)
        or set(artifact_value) != set(RAW_FIELDS)
    ):
        raise ValueError("successful validation source metadata differs")
    try:
        declared = RawArtifact(
            **{field: artifact_value[field] for field in RAW_FIELDS}
        )
    except (KeyError, TypeError) as exc:
        raise ValueError("successful validation source artifact is malformed") from exc
    store = ImmutableRawStore(snapshot.root)
    actual = store.load(declared.metadata_path)
    if asdict(actual) != asdict(declared):
        raise ValueError("successful validation source artifact differs")
    feed = _parse_feed(store.read(actual), selection)
    _require_completion_shape(feed)
    completion, terminal_end, nonmonotone, compatibility_sha = _reconcile_feed(
        snapshot.snapshot_dir,
        selection["_canonical_game"],
        feed,
        actual,
    )
    lower = _known_start_lower_bound(selection)
    if completion < lower or terminal_end < lower:
        raise ValueError(
            "successful validation completion precedes authenticated schedule evidence"
        )
    boundary = chronology.for_game(selection["game_id"])
    expected_resolution = (
        "source_supported_conservative_boundary"
        if nonmonotone or completion != terminal_end
        else "actual_completion_instant"
    )
    if (
        boundary.source_game_id != str(game_pk)
        or boundary.game_id != selection["game_id"]
        or boundary.resolution != expected_resolution
        or boundary.eligibility_at != completion
        or boundary.terminal_play_end_at != terminal_end
        or boundary.has_nonmonotone_play_end_times is not nonmonotone
        or actual.payload_sha256 not in boundary.source_payload_sha256s
        or (
            compatibility_sha is not None
            and compatibility_sha
            not in chronology.legacy_compatibility_manifest_sha256s
        )
    ):
        raise ValueError(
            "successful validation production chronology differs from raw reconciliation"
        )
    validation = {
        "production_consumer": "resolve_milb_feature_chronology",
        "chronology_result_sha256": chronology.result_sha256,
        "resolution": boundary.resolution,
        "eligibility_at": boundary.eligibility_at.isoformat(),
        "terminal_play_end_at": boundary.terminal_play_end_at.isoformat(),
        "has_nonmonotone_play_end_times": (
            boundary.has_nonmonotone_play_end_times
        ),
        "legacy_compatibility_manifest_sha256": compatibility_sha,
    }
    return validation, summary


def _reconcile_success_validation(
    snapshot: AuthenticatedSnapshot,
    selection: Mapping[str, Any],
    source: Mapping[str, Any],
    supplied: object,
    *,
    source_index_path: Path,
    source_index_sha256: str,
) -> dict[str, Any]:
    """Require exact per-attempt metadata reconstructed from trusted evidence."""
    if not isinstance(supplied, Mapping) or set(supplied) != SUCCESS_VALIDATION_FIELDS:
        raise ValueError("successful checkpoint validation metadata has unsupported shape")
    expected, summary = _derive_success_validation(
        snapshot,
        selection,
        source,
        source_index_path=source_index_path,
        source_index_sha256=source_index_sha256,
    )
    try:
        matches = canonical_bytes(dict(supplied)) == canonical_bytes(expected)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            "successful checkpoint validation metadata is malformed"
        ) from exc
    if not matches:
        raise ValueError(
            "successful checkpoint validation metadata differs from authenticated chronology"
        )
    return summary


def _load_parent_sources(
    snapshot: AuthenticatedSnapshot,
    binding: Mapping[str, Any] | None,
) -> tuple[dict[int, dict[str, Any]], dict[str, Any] | None]:
    if binding is None:
        return {}, None
    path, _value, sources = _read_source_index(snapshot.root, binding)
    candidates = {row["game_pk"] for row in snapshot.selections}
    if not set(sources).issubset(candidates):
        raise ValueError("parent source index contains a non-performance or out-of-scope game")
    summary = _validate_source_index_with_consumer(
        snapshot, path, str(binding["sha256"])
    )
    return sources, summary


def _selection_fingerprint(
    snapshot: AuthenticatedSnapshot,
    parent_source_index: Mapping[str, Any] | None,
) -> str:
    identity = {
        "schema_version": "milb_completion_history_selection_v1",
        "canonical_manifest": snapshot.manifest_binding,
        "snapshot_schema_profile": snapshot.schema_profile,
        "season": snapshot.season,
        "sport_ids": list(snapshot.sport_ids),
        "selection_policy": {
            "performance_scope": "all_canonical_completed_on_field_games",
            "include_nonregular_games": True,
            "no_play_policy": "explicit_exclusion",
            "unsupported_result_policy": "explicit_gap",
            "ordering": ["official_date", "game_pk"],
        },
        "performance_games": [_public_selection(row) for row in snapshot.selections],
        "excluded_no_performance": list(snapshot.excluded_no_performance),
        "gaps": list(snapshot.gaps),
        "parent_source_index": dict(parent_source_index) if parent_source_index else None,
    }
    return digest(canonical_bytes(identity))


def _checkpoint_ref(
    root: Path, path: str | Path | None, sha256: str | None
) -> dict[str, str] | None:
    if path is None and sha256 is None:
        return None
    if path is None or sha256 is None:
        raise ValueError("resume checkpoint requires both path and independent SHA256")
    expected = _require_digest(sha256, "resume checkpoint SHA256")
    resolved = _inside(root, path, "resume checkpoint")
    payload = resolved.read_bytes()
    if digest(payload) != expected or resolved.stem != expected:
        raise ValueError("resume checkpoint is altered or not content-addressed")
    return {"path": str(resolved.relative_to(root)), "sha256": expected}


def _load_attempt(
    root: Path,
    binding: Mapping[str, Any],
    *,
    snapshot: AuthenticatedSnapshot,
    selection_fingerprint: str,
    implementation_bindings: Mapping[str, Any],
) -> dict[str, Any]:
    _path, payload = _binding_bytes(root, binding, "checkpoint attempt")
    attempt = _json_object(payload, "checkpoint attempt")
    expected_keys = {
        "schema_version",
        "selection_fingerprint",
        "canonical_manifest",
        "parent_source_index",
        "implementation_bindings",
        "ordinal",
        "previous_checkpoint",
        "game",
        "request",
        "outcome",
        "artifact",
        "acquisition",
        "source_entry",
        "validation",
        "gap",
        "training_ready",
    }
    if set(attempt) != expected_keys or (
        attempt.get("schema_version") != ATTEMPT_SCHEMA
        or attempt.get("selection_fingerprint") != selection_fingerprint
        or attempt.get("canonical_manifest") != snapshot.manifest_binding
        or attempt.get("implementation_bindings") != implementation_bindings
        or attempt.get("training_ready") is not False
    ):
        raise ValueError("checkpoint attempt binding or schema differs")
    return dict(attempt)


def _acquisition_context(attempt: Mapping[str, Any]) -> dict[str, Any]:
    return {key: attempt[key] for key in (
        "selection_fingerprint", "canonical_manifest", "parent_source_index",
        "implementation_bindings", "ordinal", "previous_checkpoint", "game",
    )}


class AcquisitionPersistenceError(TransportError):
    """Stop transport retries after a response reaches local persistence."""


class _AcquisitionStore(ImmutableRawStore):
    """Write-ahead response evidence, using the unchanged raw store afterwards."""

    def __init__(self, root: Path, context: Mapping[str, Any]):
        super().__init__(root)
        self.context = dict(context)
        self.acquisition: dict[str, str] | None = None

    def put(self, **kwargs: Any) -> RawArtifact:
        try:
            payload = kwargs["payload"]
            response = {key: value for key, value in kwargs.items() if key != "payload"}
            response["retrieved_at"] = kwargs["retrieved_at"].isoformat()
            response.update(payload_base64=base64.b64encode(payload).decode("ascii"),
                            payload_sha256=digest(payload), byte_count=len(payload))
            self.acquisition = _write_content_addressed(
                self.root, "training/chronology/completion-history/acquisitions", {
                    "schema_version": ACQUISITION_SCHEMA,
                    "context": self.context,
                    "request": {"source_id": SOURCE_ID, "endpoint_id": FEED_ENDPOINT,
                                "url": self.context["game"]["feed_url"], "mode": "network_request"},
                    "response": response,
                    "training_ready": False,
                },
            )
            # The operator captures this independent pin *before* raw storage.
            # A cancelled put can therefore replay even a missing raw sidecar.
            print(json.dumps({"recovery_acquisition": self.acquisition,
                              "game_pk": self.context["game"]["game_pk"],
                              "previous_checkpoint": self.context["previous_checkpoint"],
                              "validation_state": "pending"}, sort_keys=True), flush=True)
            return super().put(**kwargs)
        except Exception as exc:
            # PolicyTransport retries ordinary exceptions, which could refetch
            # already acquired bytes after a local disk/validation failure.
            raise AcquisitionPersistenceError("response persistence interrupted; use the acquisition pin") from exc


def _read_acquisition(
    root: Path, binding: Mapping[str, Any]
) -> tuple[dict[str, Any], bytes]:
    _path, encoded = _binding_bytes(root, binding, "recovery acquisition")
    value = _json_object(encoded, "recovery acquisition")
    if (set(value) != {"schema_version", "context", "request", "response", "training_ready"}
            or value["schema_version"] != ACQUISITION_SCHEMA or value["training_ready"] is not False):
        raise ValueError("recovery acquisition schema differs")
    context, response = value["context"], value["response"]
    if not isinstance(context, Mapping) or set(context) != {
        "selection_fingerprint", "canonical_manifest", "parent_source_index",
        "implementation_bindings", "ordinal", "previous_checkpoint", "game",
    } or not isinstance(context.get("game"), Mapping):
        raise ValueError("recovery acquisition context is malformed")
    url = context["game"].get("feed_url")
    if value["request"] != {"source_id": SOURCE_ID, "endpoint_id": FEED_ENDPOINT,
                            "url": url, "mode": "network_request"}:
        raise ValueError("recovery acquisition request differs")
    if not isinstance(response, Mapping) or set(response) != {
        "source_id", "request_url", "retrieved_at", "source_revision", "content_type",
        "payload_base64", "payload_sha256", "byte_count",
    } or response["source_id"] != SOURCE_ID or response["request_url"] != url:
        raise ValueError("recovery acquisition response request differs")
    try:
        payload = base64.b64decode(response["payload_base64"], validate=True)
        retrieved = datetime.fromisoformat(response["retrieved_at"].replace("Z", "+00:00"))
        if retrieved.utcoffset() is None or retrieved.utcoffset().total_seconds() != 0:
            raise ValueError("retrieval must be UTC")
    except (TypeError, ValueError, AttributeError) as exc:
        raise ValueError("recovery acquisition payload or retrieval is malformed") from exc
    policy = SourcePolicies.from_file(REPO / "config/sources.yaml").admit(SOURCE_ID, FEED_ENDPOINT, url)
    if (digest(payload) != response["payload_sha256"] or type(response["byte_count"]) is not int
            or len(payload) != response["byte_count"] or len(payload) > policy.max_response_bytes
            or not isinstance(response["source_revision"], str) or not response["source_revision"]
            or (response["content_type"] is not None and not isinstance(response["content_type"], str))):
        raise ValueError("recovery acquisition payload binding differs")
    return dict(value), payload


def _verify_attempt_artifact(root: Path, attempt: Mapping[str, Any]) -> None:
    request, game = attempt.get("request"), attempt["game"]
    if not isinstance(request, Mapping) or set(request) != {
        "source_id", "endpoint_id", "url", "mode", "cache_metadata",
        "network_request", "transport_attempts", "from_cache",
    } or (request["source_id"] != SOURCE_ID or request["endpoint_id"] != FEED_ENDPOINT
          or request["url"] != game["feed_url"]):
        raise ValueError("checkpoint attempt request differs from selected game")
    mode = request["mode"]
    if mode not in {"network_request", "offline_cache_replay", "recovered_acquisition"}:
        raise ValueError("checkpoint attempt request mode differs")
    network = mode == "network_request"
    if request["network_request"] is not network:
        raise ValueError("checkpoint attempt request network flag differs")
    acquisition = attempt.get("acquisition")
    acquisition_value = None
    if acquisition is not None:
        if not isinstance(acquisition, Mapping):
            raise ValueError("checkpoint attempt acquisition is malformed")
        acquisition_value, _payload = _read_acquisition(root, acquisition)
        if mode == "offline_cache_replay":
            raise ValueError("offline request cannot claim network acquisition")
        if network and acquisition_value["context"] != _acquisition_context(attempt):
            raise ValueError("checkpoint request acquisition context differs")
    elif mode == "recovered_acquisition":
        raise ValueError("recovery request lacks acquisition")
    value = attempt.get("artifact")
    if value is None:
        if (attempt["outcome"] != "gap" or mode != "network_request" or acquisition is not None
                or request["cache_metadata"] is not None or request["from_cache"] is not None
                or request["transport_attempts"] is not None):
            raise ValueError("checkpoint request lacks its acquired artifact")
        return
    if not isinstance(value, Mapping) or set(value) != set(RAW_FIELDS):
        raise ValueError("checkpoint attempt artifact is malformed")
    try:
        declared = RawArtifact(**{field: value[field] for field in RAW_FIELDS})
    except (KeyError, TypeError) as exc:
        raise ValueError("checkpoint attempt artifact is malformed") from exc
    actual = ImmutableRawStore(root).load(declared.metadata_path)
    if asdict(actual) != asdict(declared):
        raise ValueError("checkpoint attempt raw artifact differs")
    if actual.source_id != SOURCE_ID or actual.request_url != game["feed_url"]:
        raise ValueError("checkpoint attempt raw artifact request differs")
    if request["from_cache"] is not (not network):
        raise ValueError("checkpoint attempt request cache flag differs")
    count = request["transport_attempts"]
    if network:
        max_attempts = SourcePolicies.from_file(REPO / "config/sources.yaml").admit(
            SOURCE_ID, FEED_ENDPOINT, game["feed_url"]
        ).max_attempts
        if type(count) is not int or not 1 <= count <= max_attempts or acquisition is None:
            raise ValueError("checkpoint network request attempts or acquisition differs")
    elif type(count) is not int or count != 0:
        raise ValueError("checkpoint cache request transport attempts differs")
    if mode == "offline_cache_replay":
        if request["cache_metadata"] != actual.metadata_path:
            raise ValueError("checkpoint cache request artifact differs")
    elif request["cache_metadata"] is not None:
        raise ValueError("checkpoint request has unexpected cache metadata")
    if acquisition_value is not None:
        response = acquisition_value["response"]
        for key in ("source_id", "request_url", "source_revision", "content_type", "payload_sha256", "byte_count"):
            if value[key] != response[key]:
                raise ValueError("checkpoint acquisition artifact differs")
        if datetime.fromisoformat(actual.retrieved_at.replace("Z", "+00:00")) != datetime.fromisoformat(response["retrieved_at"].replace("Z", "+00:00")):
            raise ValueError("checkpoint acquisition artifact retrieval differs")
    if attempt["outcome"] == "validated_success":
        _parse_feed(ImmutableRawStore(root).read(actual), game)
        if attempt.get("source_entry") != {"artifact": dict(value), "request_scope": {
            "game_pk": game["game_pk"], "kind": "live_feed_chronology", "season": game["season"],
        }}:
            raise ValueError("checkpoint successful source differs from attempt artifact")


def _validate_recovery(
    snapshot: AuthenticatedSnapshot, binding: Mapping[str, Any], *,
    fingerprint: str, parent: Mapping[str, Any] | None,
    state: Mapping[str, Mapping[str, str]], attempts: Sequence[Mapping[str, Any]],
    previous: Mapping[str, Any] | None, selection: Mapping[str, Any],
) -> tuple[dict[str, Any], bytes]:
    value, payload = _read_acquisition(snapshot.root, binding)
    context = value["context"]
    if (context["selection_fingerprint"] != fingerprint
            or context["canonical_manifest"] != snapshot.manifest_binding
            or context["parent_source_index"] != parent
            or context["game"] != _public_selection(selection)):
        raise ValueError("recovery acquisition manifest, parent, or selected game differs")
    _validate_implementation_bindings(snapshot.root, context["implementation_bindings"], state)
    ordinal = context["ordinal"]
    if type(ordinal) is not int or ordinal < 1:
        raise ValueError("recovery acquisition ordinal differs")
    if ordinal == len(attempts) + 1:
        if context["previous_checkpoint"] != previous:
            raise ValueError("unfinished acquisition checkpoint differs")
    elif ordinal <= len(attempts):
        original = attempts[ordinal - 1]
        if (original.get("acquisition") != binding or original.get("outcome") != "gap"
                or _acquisition_context(original) != context):
            raise ValueError("recovery acquisition does not bind a preserved failed attempt")
    else:
        raise ValueError("recovery acquisition skips checkpoint history")
    return value, payload


def _load_checkpoint_chain(
    snapshot: AuthenticatedSnapshot,
    current_ref: Mapping[str, Any] | None,
    *,
    selection_fingerprint: str,
    parent_source_index: Mapping[str, Any] | None,
    parent_sources: Mapping[int, dict[str, Any]],
    parent_consumer_validation: Mapping[str, Any] | None,
    implementation_state: Mapping[str, Mapping[str, str]],
) -> tuple[
    list[dict[str, Any]],
    dict[int, dict[str, Any]],
    dict[str, str] | None,
    dict[str, Any] | None,
    dict[str, dict[str, str]] | None,
]:
    if current_ref is None:
        return [], dict(parent_sources), None, None, None
    root = snapshot.root
    reversed_nodes: list[tuple[dict[str, str], dict[str, Any]]] = []
    seen: set[str] = set()
    cursor: Mapping[str, Any] | None = current_ref
    while cursor is not None:
        path, payload = _binding_bytes(root, cursor, "resume checkpoint")
        key = str(path)
        if key in seen:
            raise ValueError("checkpoint parent chain contains a cycle")
        seen.add(key)
        value = _json_object(payload, "resume checkpoint")
        expected_keys = {
            "schema_version",
            "selection_fingerprint",
            "canonical_manifest",
            "parent_source_index",
            "implementation_bindings",
            "ordinal",
            "previous_checkpoint",
            "latest_attempt",
            "validated_game_pks",
            "unresolved_game_pks",
            "source_index",
            "consumer_validation",
            "training_ready",
        }
        if set(value) != expected_keys or (
            value.get("schema_version") != CHECKPOINT_SCHEMA
            or value.get("selection_fingerprint") != selection_fingerprint
            or value.get("canonical_manifest") != snapshot.manifest_binding
            or value.get("parent_source_index")
            != (dict(parent_source_index) if parent_source_index else None)
            or value.get("training_ready") is not False
        ):
            raise ValueError("checkpoint schema, manifest, parent, or scope differs")
        bindings = value.get("implementation_bindings")
        if not isinstance(bindings, Mapping):
            raise ValueError("checkpoint implementation bindings are malformed")
        _validate_implementation_bindings(root, bindings, implementation_state)
        reversed_nodes.append((dict(cursor), dict(value)))
        previous = value.get("previous_checkpoint")
        if previous is not None and not isinstance(previous, Mapping):
            raise ValueError("checkpoint parent binding is malformed")
        cursor = previous

    nodes = list(reversed(reversed_nodes))
    attempts: list[dict[str, Any]] = []
    sources = dict(parent_sources)
    candidate_by_pk = {row["game_pk"]: row for row in snapshot.selections}
    prior_ref: dict[str, str] | None = None
    source_index: dict[str, str] | None = (
        dict(parent_source_index) if parent_source_index else None
    )
    consumer_validation: dict[str, Any] | None = (
        dict(parent_consumer_validation) if parent_consumer_validation else None
    )
    implementation_bindings: dict[str, dict[str, str]] | None = None
    for ordinal, (node_ref, node) in enumerate(nodes, start=1):
        if node.get("ordinal") != ordinal or node.get("previous_checkpoint") != prior_ref:
            raise ValueError("checkpoint parent chain ordinal differs")
        latest = node.get("latest_attempt")
        bindings = node.get("implementation_bindings")
        if not isinstance(latest, Mapping) or not isinstance(bindings, Mapping):
            raise ValueError("checkpoint attempt or implementation binding is malformed")
        attempt = _load_attempt(
            root,
            latest,
            snapshot=snapshot,
            selection_fingerprint=selection_fingerprint,
            implementation_bindings=bindings,
        )
        if attempt.get("ordinal") != ordinal or attempt.get("previous_checkpoint") != prior_ref:
            raise ValueError("checkpoint attempt ordinal or parent differs")
        if attempt.get("parent_source_index") != (
            dict(parent_source_index) if parent_source_index else None
        ):
            raise ValueError("checkpoint attempt parent source index differs")
        game = attempt.get("game")
        if not isinstance(game, Mapping) or type(game.get("game_pk")) is not int:
            raise ValueError("checkpoint attempt game binding is malformed")
        game_pk = int(game["game_pk"])
        candidate = candidate_by_pk.get(game_pk)
        if candidate is None or dict(game) != _public_selection(candidate):
            raise ValueError("checkpoint attempt game is outside deterministic selection")
        if game_pk in sources:
            raise ValueError("checkpoint retries an already validated success")
        _verify_attempt_artifact(root, attempt)
        outcome = attempt.get("outcome")
        if outcome == "validated_success":
            source = attempt.get("source_entry")
            if not isinstance(source, Mapping) or _source_entry_game_pk(source) != game_pk:
                raise ValueError("successful checkpoint attempt lacks a bound source")
            if attempt.get("gap") is not None or not isinstance(attempt.get("validation"), Mapping):
                raise ValueError("successful checkpoint attempt has contradictory gap state")
            expected_sources = {
                **sources,
                game_pk: {
                    "artifact": dict(source["artifact"]),
                    "request_scope": dict(source["request_scope"]),
                },
            }
            expected_index = node.get("source_index")
            if not isinstance(expected_index, Mapping):
                raise ValueError("successful checkpoint lacks a source index")
            index_path, index_value, indexed_sources = _read_source_index(root, expected_index)
            if indexed_sources != expected_sources:
                raise ValueError("checkpoint source index differs from validated successes")
            acquisition = index_value["acquisition_code"]
            policy = index_value["source_policy"]
            if acquisition != {
                "path": bindings["collector"]["path"],
                "sha256": bindings["collector"]["sha256"],
            } or policy != {
                "path": bindings["source_policy"]["path"],
                "sha256": bindings["source_policy"]["sha256"],
            }:
                raise ValueError("checkpoint source index code or policy binding differs")
            actual_summary = _reconcile_success_validation(
                snapshot,
                candidate,
                source,
                attempt.get("validation"),
                source_index_path=index_path,
                source_index_sha256=str(expected_index["sha256"]),
            )
            node_validation = node.get("consumer_validation")
            if not isinstance(node_validation, Mapping) or dict(node_validation) != actual_summary:
                raise ValueError("checkpoint consumer validation differs on replay")
            sources = expected_sources
            source_index = dict(expected_index)
            consumer_validation = dict(node_validation)
        elif outcome == "gap":
            if (
                attempt.get("source_entry") is not None
                or attempt.get("validation") is not None
                or not isinstance(attempt.get("gap"), Mapping)
            ):
                raise ValueError("gap checkpoint attempt has contradictory success state")
            if node.get("source_index") != source_index:
                raise ValueError("gap checkpoint silently changed the source index")
            if node.get("consumer_validation") != consumer_validation:
                raise ValueError("gap checkpoint silently changed consumer validation")
        else:
            raise ValueError("checkpoint attempt has an unsupported outcome")
        if attempt["request"]["mode"] == "recovered_acquisition":
            _validate_recovery(
                snapshot, attempt["acquisition"], fingerprint=selection_fingerprint,
                parent=parent_source_index, state=implementation_state,
                attempts=attempts, previous=prior_ref, selection=candidate,
            )
        validated = sorted(sources)
        unresolved = sorted(set(candidate_by_pk) - set(sources))
        if node.get("validated_game_pks") != validated or node.get("unresolved_game_pks") != unresolved:
            raise ValueError("checkpoint request accounting differs")
        attempts.append(attempt)
        implementation_bindings = {key: dict(value) for key, value in bindings.items()}
        prior_ref = node_ref

    if source_index is not None:
        index_path, _value, final_sources = _read_source_index(root, source_index)
        if final_sources != sources:
            raise ValueError("resume source index differs from checkpoint successes")
        actual_summary = _validate_source_index_with_consumer(
            snapshot, index_path, source_index["sha256"]
        )
        if actual_summary != consumer_validation:
            raise ValueError("checkpoint consumer validation differs on replay")
    return attempts, sources, prior_ref, consumer_validation, implementation_bindings


def _parent_binding(
    root: Path,
    path: str | Path | None,
    sha256: str | None,
) -> dict[str, str] | None:
    if path is None and sha256 is None:
        return None
    if path is None or sha256 is None:
        raise ValueError("parent source index requires both path and independent SHA256")
    expected = _require_digest(sha256, "parent source index SHA256")
    resolved = _inside(root, path, "parent source index")
    if digest(resolved.read_bytes()) != expected:
        raise ValueError("parent source index hash differs")
    if resolved.stem != expected:
        raise ValueError("parent source index is not content-addressed")
    return {"path": str(resolved.relative_to(root)), "sha256": expected}


def build_plan(
    root: Path,
    *,
    snapshot_manifest: str | Path,
    snapshot_sha256: str,
    limit: int,
    parent_source_index: str | Path | None = None,
    parent_source_sha256: str | None = None,
    resume_checkpoint: str | Path | None = None,
    resume_sha256: str | None = None,
    recover_acquisition: str | Path | None = None,
    recover_sha256: str | None = None,
) -> dict[str, Any]:
    """Return a deterministic authenticated plan without network or writes."""
    if type(limit) is not int or limit < 1:
        raise ValueError("an explicit positive request limit is required")
    root = root.resolve(strict=True)
    snapshot = authenticate_snapshot(root, snapshot_manifest, snapshot_sha256)
    parent_binding = _parent_binding(root, parent_source_index, parent_source_sha256)
    parent_sources, parent_summary = _load_parent_sources(snapshot, parent_binding)
    fingerprint = _selection_fingerprint(snapshot, parent_binding)
    implementation_state = _implementation_state()
    checkpoint = _checkpoint_ref(root, resume_checkpoint, resume_sha256)
    attempts, sources, current_checkpoint, consumer_validation, _bindings = (
        _load_checkpoint_chain(
            snapshot,
            checkpoint,
            selection_fingerprint=fingerprint,
            parent_source_index=parent_binding,
            parent_sources=parent_sources,
            parent_consumer_validation=parent_summary,
            implementation_state=implementation_state,
        )
    )
    if not attempts:
        consumer_validation = parent_summary
    candidate_by_pk = {row["game_pk"]: row for row in snapshot.selections}
    unresolved_pks = [
        row["game_pk"] for row in snapshot.selections if row["game_pk"] not in sources
    ]
    selected_pks = unresolved_pks[:limit]
    remaining_pks = unresolved_pks[limit:]
    recovery_ref = None
    if recover_acquisition is not None or recover_sha256 is not None:
        if recover_acquisition is None or recover_sha256 is None:
            raise ValueError("recovery acquisition requires both path and independent SHA256")
        recovery_path = _inside(root, recover_acquisition, "recovery acquisition")
        recovery_ref = {"path": str(recovery_path.relative_to(root)),
                        "sha256": _require_digest(recover_sha256, "recovery acquisition SHA256")}
        recovery_value, _payload = _read_acquisition(root, recovery_ref)
        recovery_pk = recovery_value["context"]["game"].get("game_pk")
        if type(recovery_pk) is not int or recovery_pk not in unresolved_pks:
            raise ValueError("recovery acquisition has no unresolved selected game")
        _validate_recovery(
            snapshot, recovery_ref, fingerprint=fingerprint, parent=parent_binding,
            state=implementation_state, attempts=attempts, previous=current_checkpoint,
            selection=candidate_by_pk[recovery_pk],
        )
        ordered = [recovery_pk, *(pk for pk in unresolved_pks if pk != recovery_pk)]
        selected_pks, remaining_pks = ordered[:limit], ordered[limit:]
    plan_identity = {
        "selection_fingerprint": fingerprint,
        "implementation_state": implementation_state,
        "request_cap": limit,
        "resume_checkpoint": current_checkpoint,
        "recovery_acquisition": recovery_ref,
        "recovery_pending_game_count": int(recovery_ref is not None),
        "already_validated_game_pks": sorted(sources),
        "selected_game_pks": selected_pks,
        "remaining_game_pks": remaining_pks,
    }
    plan_fingerprint = digest(canonical_bytes(plan_identity))
    return {
        "schema_version": PLAN_SCHEMA,
        "mode": "read_only_plan",
        "network": False,
        "writes": False,
        "training_ready": False,
        "canonical_manifest": snapshot.manifest_binding,
        "snapshot_id": snapshot.snapshot_id,
        "snapshot_schema_profile": snapshot.schema_profile,
        "season": snapshot.season,
        "sport_ids": list(snapshot.sport_ids),
        "selection_scope": {
            "performance_scope": "all_canonical_completed_on_field_games",
            "include_nonregular_games": True,
            "no_play_policy": "explicit_exclusion",
            "unsupported_result_policy": "explicit_gap",
            "ordering": ["official_date", "game_pk"],
        },
        "selection_fingerprint": fingerprint,
        "plan_fingerprint": plan_fingerprint,
        "implementation_state": implementation_state,
        "parent_source_index": parent_binding,
        "resume_checkpoint": current_checkpoint,
        "recovery_acquisition": recovery_ref,
        "recovery_pending_game_count": int(recovery_ref is not None),
        "invocation_ordering": "explicit_recovery_first_then_official_date_game_pk",
        "consumer_validation": consumer_validation,
        "request_cap": limit,
        "attempt_count": len(attempts),
        "counts": {
            "canonical_games": (
                len(snapshot.selections)
                + len(snapshot.excluded_no_performance)
                + len(snapshot.gaps)
            ),
            "performance_games": len(snapshot.selections),
            "already_validated": len(sources),
            "unresolved": len(unresolved_pks),
            "selected": len(selected_pks),
            "excluded_no_performance": len(snapshot.excluded_no_performance),
            "unsupported_gaps": len(snapshot.gaps),
            "remaining": len(remaining_pks),
            "nonregular_performance_games": sum(
                row["nonregular_game"] for row in snapshot.selections
            ),
        },
        "already_validated": [
            _public_selection(candidate_by_pk[game_pk]) for game_pk in sorted(sources)
        ],
        "unresolved": [_public_selection(candidate_by_pk[game_pk]) for game_pk in unresolved_pks],
        "selected": [_public_selection(candidate_by_pk[game_pk]) for game_pk in selected_pks],
        "remaining": [_public_selection(candidate_by_pk[game_pk]) for game_pk in remaining_pks],
        "excluded_no_performance": list(snapshot.excluded_no_performance),
        "gaps": list(snapshot.gaps),
    }


def _parse_cache_bindings(
    values: Sequence[str] | Mapping[int, str],
    selected_pks: Sequence[int],
) -> dict[int, str]:
    if isinstance(values, Mapping):
        parsed = {int(key): str(value) for key, value in values.items()}
    else:
        parsed: dict[int, str] = {}
        positional: list[str] = []
        for value in values:
            game, separator, path = value.partition("=")
            if separator:
                if not game.isdigit() or int(game) in parsed or not path:
                    raise ValueError("cache binding must be unique GAME_PK=METADATA_PATH")
                parsed[int(game)] = path
            else:
                positional.append(value)
        unbound = [game_pk for game_pk in selected_pks if game_pk not in parsed]
        if len(positional) != len(unbound):
            raise ValueError("offline mode requires one explicit cache binding per selected game")
        parsed.update(zip(unbound, positional, strict=True))
    if set(parsed) != set(selected_pks):
        raise ValueError("offline cache bindings differ from the deterministic selected games")
    return parsed


def _parse_feed(payload: bytes, selection: Mapping[str, Any]) -> Mapping[str, Any]:
    if not payload:
        raise CompletionEvidenceError("missing_response", "completion feed response is empty")
    try:
        body = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CompletionEvidenceError(
            "corrupt_response", "completion feed response is not valid JSON"
        ) from exc
    if not isinstance(body, Mapping):
        raise CompletionEvidenceError(
            "corrupt_response", "completion feed response must be an object"
        )
    if body.get("gamePk") is None:
        raise CompletionEvidenceError("missing_response", "completion feed lacks gamePk")
    if str(body.get("gamePk")) != str(selection["game_pk"]):
        raise CompletionEvidenceError("mismatching_response", "completion feed game differs")
    game_data = body.get("gameData")
    if not isinstance(game_data, Mapping):
        raise CompletionEvidenceError("missing_response", "completion feed lacks gameData")
    game = game_data.get("game")
    if not isinstance(game, Mapping):
        raise CompletionEvidenceError("missing_response", "completion feed lacks game identity")
    if str(game.get("season")) != str(selection["season"]):
        raise CompletionEvidenceError("mismatching_response", "completion feed season differs")
    if game.get("type") != selection["game_type"]:
        raise CompletionEvidenceError("mismatching_response", "completion feed game type differs")
    teams = game_data.get("teams")
    if not isinstance(teams, Mapping):
        raise CompletionEvidenceError(
            "missing_response", "completion feed lacks dated team identity"
        )
    for side in ("away", "home"):
        team = teams.get(side)
        if not isinstance(team, Mapping):
            raise CompletionEvidenceError(
                "missing_response", "completion feed lacks dated team identity"
            )
        if str(team.get("season")) != str(selection["season"]):
            raise CompletionEvidenceError(
                "mismatching_response", "completion feed team season differs"
            )
        sport = team.get("sport")
        if not isinstance(sport, Mapping) or sport.get("id") != selection["sport_id"]:
            raise CompletionEvidenceError("mismatching_response", "completion feed sport differs")
    return body


def _require_completion_shape(feed: Mapping[str, Any]) -> None:
    game_data = feed.get("gameData")
    if not isinstance(game_data, Mapping):
        raise CompletionEvidenceError("missing_response", "completion feed lacks gameData")
    status = game_data.get("status")
    if status is not None and not isinstance(status, Mapping):
        raise CompletionEvidenceError("corrupt_response", "completion feed status is malformed")
    if not _terminal_detail(game_data):
        raise CompletionEvidenceError(
            "nonterminal_response", "completion feed is not terminal Final evidence"
        )
    live_data = feed.get("liveData")
    if not isinstance(live_data, Mapping):
        raise CompletionEvidenceError(
            "missing_play_history", "completion feed lacks liveData"
        )
    plays_value = live_data.get("plays")
    if not isinstance(plays_value, Mapping):
        if plays_value is None:
            raise CompletionEvidenceError(
                "missing_play_history", "completion feed lacks play history"
            )
        raise CompletionEvidenceError("corrupt_response", "completion feed plays are malformed")
    plays = plays_value.get("allPlays")
    if plays is None or plays == []:
        raise CompletionEvidenceError(
            "missing_play_history", "completion feed lacks completed play history"
        )
    if not isinstance(plays, list) or any(not isinstance(row, Mapping) for row in plays):
        raise CompletionEvidenceError("corrupt_response", "completion play history is malformed")
    about = [row.get("about") for row in plays]
    if any(not isinstance(row, Mapping) for row in about):
        raise CompletionEvidenceError(
            "incomplete_play_history", "completion play history lacks typed about records"
        )
    indexes = [row.get("atBatIndex") for row in about]
    if indexes != list(range(len(plays))) or any(
        row.get("isComplete") is not True or row.get("endTime") is None for row in about
    ):
        raise CompletionEvidenceError(
            "incomplete_play_history",
            "completion play history is incomplete, untimed, or reordered",
        )
    current_play = plays_value.get("currentPlay")
    current = current_play.get("about") if isinstance(current_play, Mapping) else None
    if (
        not isinstance(current, Mapping)
        or current.get("atBatIndex") != indexes[-1]
        or current.get("isComplete") is not True
        or current.get("endTime") is None
    ):
        raise CompletionEvidenceError(
            "incomplete_play_history", "completion current terminal play conflicts"
        )


def _known_start_lower_bound(selection: Mapping[str, Any]) -> datetime:
    values: list[datetime] = []
    resumes: list[datetime] = []
    for row in selection["_schedule_variants"]:
        for field in ("gameDate",):
            value = row.get(field)
            if value is not None:
                values.append(datetime.fromisoformat(str(value).replace("Z", "+00:00")))
        for field in ("resumeDate",):
            value = row.get(field)
            if value is not None:
                resumes.append(datetime.fromisoformat(str(value).replace("Z", "+00:00")))
        if row.get("resumedFrom") is not None and row.get("gameDate") is not None:
            resumes.append(
                datetime.fromisoformat(str(row["gameDate"]).replace("Z", "+00:00"))
            )
    if not values:
        raise ValueError("authenticated schedule lacks a known game start")
    return max(resumes) if resumes else max(values)


def _classify_reconciliation_error(error: Exception) -> str:
    message = str(error).lower()
    if "terminal final" in message:
        return "nonterminal_response"
    if any(
        token in message
        for token in (
            "play history",
            "play identity",
            "terminal play",
            "untimed play",
            "play endtime",
            "atbatindex",
        )
    ):
        return "incomplete_play_history"
    if any(token in message for token in ("retrieval", "lower bound", "precedes the known")):
        return "invalid_completion_timing"
    if "malformed" in message or "valid json" in message:
        return "corrupt_response"
    return "mismatching_response"


def _error_record(error: BaseException) -> dict[str, Any]:
    result: dict[str, Any] = {"type": type(error).__name__, "message": str(error)}
    current: BaseException | None = error
    visited: set[int] = set()
    while current is not None and id(current) not in visited:
        visited.add(id(current))
        status = getattr(current, "status_code", None)
        if type(status) is int:
            result["status_code"] = status
            break
        current = current.__cause__ or current.__context__
    return result


def _source_index_value(
    sources: Mapping[int, Mapping[str, Any]],
    bindings: Mapping[str, Mapping[str, str]],
) -> dict[str, Any]:
    return {
        "schema_version": SOURCE_INDEX_SCHEMA,
        "provenance": "real",
        "source_vintage": "retrospective_archived_retrieval",
        "training_ready": False,
        "source_policy": {
            "path": bindings["source_policy"]["path"],
            "sha256": bindings["source_policy"]["sha256"],
        },
        "acquisition_code": {
            "path": bindings["collector"]["path"],
            "sha256": bindings["collector"]["sha256"],
        },
        "sources": [dict(sources[game_pk]) for game_pk in sorted(sources)],
    }


def _publish_validated_index(
    snapshot: AuthenticatedSnapshot,
    sources: Mapping[int, Mapping[str, Any]],
    bindings: Mapping[str, Mapping[str, str]],
) -> tuple[dict[str, str], dict[str, Any]]:
    value = _source_index_value(sources, bindings)
    data = pretty_bytes(value)
    sha256 = digest(data)
    staging = snapshot.root / "training/chronology/completion-history/validation-indexes" / f"{sha256}.json"
    write_immutable(staging, data)
    _validate_source_index_with_consumer(snapshot, staging, sha256)
    published = snapshot.root / "training/chronology/sources" / f"{sha256}.json"
    write_immutable(published, data)
    # The chronology result binds the supplied index path as well as its hash,
    # so persist the summary from the published path rather than the staging
    # path used to gate publication.
    summary = _validate_source_index_with_consumer(snapshot, published, sha256)
    return {"path": str(published.relative_to(snapshot.root)), "sha256": sha256}, summary


def _validate_checkpoint_transition(
    snapshot: AuthenticatedSnapshot,
    attempt: Mapping[str, Any],
    *,
    bindings: Mapping[str, Mapping[str, str]],
    previous_state: _ValidatedState,
    next_state: _ValidatedState,
) -> None:
    """Reject a checkpoint transition unless production replay can accept it."""
    _verify_attempt_artifact(snapshot.root, attempt)
    game_pk = int(attempt["game"]["game_pk"])
    candidate = next(
        (row for row in snapshot.selections if row["game_pk"] == game_pk), None
    )
    if candidate is None or attempt.get("game") != _public_selection(candidate):
        raise ValueError("checkpoint attempt game is outside deterministic selection")
    if game_pk in previous_state.sources:
        raise ValueError("checkpoint retries an already validated success")
    outcome = attempt.get("outcome")
    if outcome == "validated_success":
        source = attempt.get("source_entry")
        if not isinstance(source, Mapping) or _source_entry_game_pk(source) != game_pk:
            raise ValueError("successful checkpoint attempt lacks a bound source")
        if attempt.get("gap") is not None or not isinstance(
            attempt.get("validation"), Mapping
        ):
            raise ValueError("successful checkpoint attempt has contradictory gap state")
        expected_sources = {
            **previous_state.sources,
            game_pk: {
                "artifact": dict(source["artifact"]),
                "request_scope": dict(source["request_scope"]),
            },
        }
        if next_state.sources != expected_sources:
            raise ValueError("successful checkpoint state differs from its bound source")
        expected_index = next_state.source_index
        if not isinstance(expected_index, Mapping):
            raise ValueError("successful checkpoint lacks a source index")
        index_path, index_value, indexed_sources = _read_source_index(
            snapshot.root, expected_index
        )
        if indexed_sources != expected_sources:
            raise ValueError("checkpoint source index differs from validated successes")
        if index_value["acquisition_code"] != {
            "path": bindings["collector"]["path"],
            "sha256": bindings["collector"]["sha256"],
        } or index_value["source_policy"] != {
            "path": bindings["source_policy"]["path"],
            "sha256": bindings["source_policy"]["sha256"],
        }:
            raise ValueError("checkpoint source index code or policy binding differs")
        actual_summary = _reconcile_success_validation(
            snapshot,
            candidate,
            source,
            attempt.get("validation"),
            source_index_path=index_path,
            source_index_sha256=str(expected_index["sha256"]),
        )
        if actual_summary != next_state.consumer_validation:
            raise ValueError("checkpoint consumer validation differs before publication")
    elif outcome == "gap":
        if (
            attempt.get("source_entry") is not None
            or attempt.get("validation") is not None
            or not isinstance(attempt.get("gap"), Mapping)
        ):
            raise ValueError("gap checkpoint attempt has contradictory success state")
        if next_state != previous_state:
            raise ValueError("gap checkpoint cannot change validated source state")
    else:
        raise ValueError("checkpoint attempt has an unsupported outcome")


def _persist_attempt_and_checkpoint(
    snapshot: AuthenticatedSnapshot,
    *,
    fingerprint: str,
    parent_source_index: Mapping[str, Any] | None,
    bindings: Mapping[str, Mapping[str, str]],
    previous_checkpoint: Mapping[str, Any] | None,
    ordinal: int,
    selection: Mapping[str, Any],
    request: Mapping[str, Any],
    outcome: str,
    artifact: Mapping[str, Any] | None,
    acquisition: Mapping[str, Any] | None,
    source_entry: Mapping[str, Any] | None,
    validation: Mapping[str, Any] | None,
    gap: Mapping[str, Any] | None,
    previous_state: _ValidatedState,
    next_state: _ValidatedState,
) -> tuple[dict[str, str], dict[str, str]]:
    parent = dict(parent_source_index) if parent_source_index else None
    previous = dict(previous_checkpoint) if previous_checkpoint else None
    attempt = {
        "schema_version": ATTEMPT_SCHEMA,
        "selection_fingerprint": fingerprint,
        "canonical_manifest": snapshot.manifest_binding,
        "parent_source_index": parent,
        "implementation_bindings": {key: dict(value) for key, value in bindings.items()},
        "ordinal": ordinal,
        "previous_checkpoint": previous,
        "game": _public_selection(selection),
        "request": dict(request),
        "outcome": outcome,
        "artifact": dict(artifact) if artifact else None,
        "acquisition": dict(acquisition) if acquisition else None,
        "source_entry": dict(source_entry) if source_entry else None,
        "validation": dict(validation) if validation is not None else None,
        "gap": dict(gap) if gap else None,
        "training_ready": False,
    }
    # Preflight the complete transition before either its attempt or checkpoint
    # can become durable. This keeps gap state equal to its predecessor and
    # makes every checkpoint file that reaches immutable storage replayable.
    _validate_checkpoint_transition(
        snapshot,
        attempt,
        bindings=bindings,
        previous_state=previous_state,
        next_state=next_state,
    )
    attempt_ref = _write_content_addressed(
        snapshot.root,
        "training/chronology/completion-history/attempts",
        attempt,
    )
    candidate_pks = {row["game_pk"] for row in snapshot.selections}
    checkpoint = {
        "schema_version": CHECKPOINT_SCHEMA,
        "selection_fingerprint": fingerprint,
        "canonical_manifest": snapshot.manifest_binding,
        "parent_source_index": parent,
        "implementation_bindings": {key: dict(value) for key, value in bindings.items()},
        "ordinal": ordinal,
        "previous_checkpoint": previous,
        "latest_attempt": attempt_ref,
        "validated_game_pks": sorted(next_state.sources),
        "unresolved_game_pks": sorted(candidate_pks - set(next_state.sources)),
        "source_index": (
            dict(next_state.source_index) if next_state.source_index else None
        ),
        "consumer_validation": (
            dict(next_state.consumer_validation)
            if next_state.consumer_validation
            else None
        ),
        "training_ready": False,
    }
    checkpoint_ref = _write_content_addressed(
        snapshot.root,
        "training/chronology/completion-history/checkpoints",
        checkpoint,
    )
    return attempt_ref, checkpoint_ref


def execute(
    root: Path,
    *,
    snapshot_manifest: str | Path,
    snapshot_sha256: str,
    limit: int,
    run: bool,
    offline: bool,
    parent_source_index: str | Path | None = None,
    parent_source_sha256: str | None = None,
    resume_checkpoint: str | Path | None = None,
    resume_sha256: str | None = None,
    recover_acquisition: str | Path | None = None,
    recover_sha256: str | None = None,
    cache_metadata: Sequence[str] | Mapping[int, str] = (),
    network: Any | None = None,
    after_checkpoint: Callable[[dict[str, str], dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Execute one bounded network or explicit-cache acquisition invocation."""
    if run == offline:
        raise ValueError("choose exactly one of run or offline mode")
    initial_plan = build_plan(
        root,
        snapshot_manifest=snapshot_manifest,
        snapshot_sha256=snapshot_sha256,
        limit=limit,
        parent_source_index=parent_source_index,
        parent_source_sha256=parent_source_sha256,
        resume_checkpoint=resume_checkpoint,
        resume_sha256=resume_sha256,
        recover_acquisition=recover_acquisition,
        recover_sha256=recover_sha256,
    )
    selected_pks = [row["game_pk"] for row in initial_plan["selected"]]
    recovery_ref = initial_plan["recovery_acquisition"]
    recovery_pk = selected_pks[0] if recovery_ref else None
    if run and cache_metadata:
        raise ValueError("network mode does not accept cache metadata; use offline mode")
    caches = _parse_cache_bindings(cache_metadata, [pk for pk in selected_pks if pk != recovery_pk]) if offline else {}
    root = root.resolve(strict=True)

    with WriterLock(root, "t18_acquisition"), WriterLock(root, "mlb_ingest"):
        # Re-authenticate every input after both leases are held.  A source
        # worker cannot swap a manifest, parent, or checkpoint between plan and
        # acquisition.
        locked_plan = build_plan(
            root,
            snapshot_manifest=snapshot_manifest,
            snapshot_sha256=snapshot_sha256,
            limit=limit,
            parent_source_index=parent_source_index,
            parent_source_sha256=parent_source_sha256,
            resume_checkpoint=resume_checkpoint,
            resume_sha256=resume_sha256,
            recover_acquisition=recover_acquisition,
            recover_sha256=recover_sha256,
        )
        if locked_plan != initial_plan:
            raise ValueError("authenticated completion plan changed before lock acquisition")
        snapshot = authenticate_snapshot(root, snapshot_manifest, snapshot_sha256)
        parent_binding = _parent_binding(root, parent_source_index, parent_source_sha256)
        parent_sources, parent_summary = _load_parent_sources(snapshot, parent_binding)
        fingerprint = initial_plan["selection_fingerprint"]
        state = _implementation_state()
        bindings = _archive_implementation(root, state)
        checkpoint_input = _checkpoint_ref(root, resume_checkpoint, resume_sha256)
        attempts, sources, current_checkpoint, consumer_validation, prior_bindings = (
            _load_checkpoint_chain(
                snapshot,
                checkpoint_input,
                selection_fingerprint=fingerprint,
                parent_source_index=parent_binding,
                parent_sources=parent_sources,
                parent_consumer_validation=parent_summary,
                implementation_state=state,
            )
        )
        if prior_bindings is not None and prior_bindings != bindings:
            raise ValueError("resume implementation archive state differs")
        if not attempts:
            consumer_validation = parent_summary
        current_index: dict[str, str] | None = None
        if current_checkpoint is not None:
            _path, checkpoint_payload = _binding_bytes(
                root, current_checkpoint, "resume checkpoint"
            )
            current_value = _json_object(checkpoint_payload, "resume checkpoint")
            if isinstance(current_value.get("source_index"), Mapping):
                current_index = dict(current_value["source_index"])
        elif parent_binding is not None:
            current_index = dict(parent_binding)
        committed_state = _validated_state(
            sources, current_index, consumer_validation
        )

        selected_by_pk = {row["game_pk"]: row for row in snapshot.selections}
        transport = PolicyTransport(
            SourcePolicies.from_file(REPO / "config/sources.yaml"),
            ImmutableRawStore(root),
            offline=offline,
            **({"network": network} if network is not None else {}),
        )
        invocation_attempts: list[dict[str, Any]] = []
        for game_pk in selected_pks:
            if game_pk in committed_state.sources:
                raise ValueError("restart attempted to request an already validated game")
            selection = selected_by_pk[game_pk]
            ordinal = len(attempts) + 1
            recovering = game_pk == recovery_pk
            acquisition_store = _AcquisitionStore(root, {
                "selection_fingerprint": fingerprint,
                "canonical_manifest": snapshot.manifest_binding,
                "parent_source_index": parent_binding,
                "implementation_bindings": bindings,
                "ordinal": ordinal,
                "previous_checkpoint": current_checkpoint,
                "game": _public_selection(selection),
            })
            transport.store = acquisition_store
            request: dict[str, Any] = {
                "source_id": SOURCE_ID,
                "endpoint_id": FEED_ENDPOINT,
                "url": selection["feed_url"],
                "mode": "recovered_acquisition" if recovering else "network_request" if run else "offline_cache_replay",
                "cache_metadata": caches.get(game_pk),
                "network_request": run and not recovering,
                "transport_attempts": None,
                "from_cache": None,
            }
            artifact_value: dict[str, Any] | None = None
            source_entry: dict[str, Any] | None = None
            validation: dict[str, Any] | None = None
            gap: dict[str, Any] | None = None
            candidate_state: _ValidatedState | None = None
            try:
                if recovering:
                    recovered, payload = _read_acquisition(root, recovery_ref)
                    response = recovered["response"]
                    try:
                        artifact = ImmutableRawStore(root).put(
                            source_id=response["source_id"], payload=payload,
                            retrieved_at=datetime.fromisoformat(response["retrieved_at"].replace("Z", "+00:00")),
                            source_revision=response["source_revision"],
                            request_url=response["request_url"], content_type=response["content_type"],
                        )
                    except Exception as exc:
                        raise AcquisitionPersistenceError("recovery raw persistence failed; retain acquisition pin") from exc
                    result = FetchResult(artifact, payload, True, 0)
                else:
                    try:
                        result = transport.fetch(
                            SOURCE_ID,
                            FEED_ENDPOINT,
                            selection["feed_url"],
                            cache_metadata=caches.get(game_pk),
                        )
                    except (EndpointNotAdmittedError, OfflineError):
                        # Preserve the transport contract for a disallowed
                        # request or absent explicit binding.  Both already
                        # fail before any attempt/checkpoint publication.
                        raise
                    except Exception as exc:
                        # A missing or corrupt sidecar is untrusted operator
                        # input, not source evidence.  The same applies to any
                        # other failure before offline transport returns an
                        # authenticated artifact (including containment and
                        # request-correlation rejection).  Publishing it as an
                        # artifact-free offline gap would create a checkpoint
                        # that strict replay must reject and would poison every
                        # descendant.  Preserve the prior checkpoint and make
                        # the same deterministic game immediately retryable.
                        if not offline:
                            raise
                        raise OfflineCacheAuthenticationError(
                            game_pk=game_pk,
                            cache_metadata=caches[game_pk],
                            previous_checkpoint=current_checkpoint,
                        ) from exc
                request["transport_attempts"] = result.attempts
                request["from_cache"] = result.from_cache
                artifact_value = asdict(result.artifact)
                feed = _parse_feed(result.payload, selection)
                _require_completion_shape(feed)
                completion, terminal_end, _nonmonotone, _compatibility_sha = _reconcile_feed(
                    snapshot.snapshot_dir,
                    selection["_canonical_game"],
                    feed,
                    result.artifact,
                )
                lower = _known_start_lower_bound(selection)
                if completion < lower or terminal_end < lower:
                    raise CompletionEvidenceError(
                        "invalid_completion_timing",
                        "completion feed precedes authenticated schedule start or resumption",
                    )
                source_entry = {
                    "artifact": artifact_value,
                    "request_scope": {
                        "game_pk": game_pk,
                        "kind": "live_feed_chronology",
                        "season": selection["season"],
                    },
                }
                candidate_sources = {**committed_state.sources, game_pk: source_entry}
                try:
                    candidate_index, candidate_summary = _publish_validated_index(
                        snapshot, candidate_sources, bindings
                    )
                    validation, authoritative_summary = _derive_success_validation(
                        snapshot,
                        selection,
                        source_entry,
                        source_index_path=_inside(
                            snapshot.root,
                            candidate_index["path"],
                            "candidate source index",
                        ),
                        source_index_sha256=candidate_index["sha256"],
                    )
                    if authoritative_summary != candidate_summary:
                        raise ValueError(
                            "candidate consumer summary differs during validation derivation"
                        )
                except Exception as exc:
                    raise CompletionEvidenceError(
                        _classify_reconciliation_error(exc),
                        f"production chronology consumer rejected feed: {exc}",
                    ) from exc
                candidate_state = _validated_state(
                    candidate_sources, candidate_index, candidate_summary
                )
                outcome = "validated_success"
            except (
                EndpointNotAdmittedError,
                OfflineError,
                AcquisitionPersistenceError,
                OfflineCacheAuthenticationError,
            ):
                raise
            except KeyboardInterrupt as exc:
                if artifact_value is None:
                    raise
                gap = {
                    "reason": "cancelled_after_raw_acquisition",
                    "error": _error_record(exc),
                    "retryable": True,
                    "evidence_basis": "preserved_raw_attempt",
                }
                outcome = "gap"
            except CompletionEvidenceError as exc:
                gap = {
                    "reason": exc.reason,
                    "error": _error_record(exc),
                    "retryable": True,
                    "evidence_basis": (
                        "authenticated_raw_response" if artifact_value else "request_attempt"
                    ),
                }
                outcome = "gap"
            except TransportError as exc:
                error = _error_record(exc)
                gap = {
                    "reason": "http_error" if "status_code" in error else "source_unavailable",
                    "error": error,
                    "retryable": True,
                    "evidence_basis": "observed_network_attempt",
                }
                outcome = "gap"
            except (OSError, RuntimeError, TypeError, ValueError) as exc:
                gap = {
                    "reason": _classify_reconciliation_error(exc),
                    "error": _error_record(exc),
                    "retryable": True,
                    "evidence_basis": (
                        "authenticated_raw_response" if artifact_value else "request_attempt"
                    ),
                }
                outcome = "gap"

            next_state = (
                candidate_state
                if outcome == "validated_success" and candidate_state is not None
                else committed_state
            )
            attempt_ref, next_checkpoint = _persist_attempt_and_checkpoint(
                snapshot,
                fingerprint=fingerprint,
                parent_source_index=parent_binding,
                bindings=bindings,
                previous_checkpoint=current_checkpoint,
                ordinal=ordinal,
                selection=selection,
                request=request,
                outcome=outcome,
                artifact=artifact_value,
                acquisition=recovery_ref if recovering else acquisition_store.acquisition,
                source_entry=source_entry if outcome == "validated_success" else None,
                validation=validation if outcome == "validated_success" else None,
                gap=gap if outcome == "gap" else None,
                previous_state=committed_state,
                next_state=next_state,
            )
            attempt_event = {
                "game_pk": game_pk,
                "outcome": outcome,
                "attempt": attempt_ref,
                "checkpoint": next_checkpoint,
                "source_index": next_state.source_index,
                "gap": gap,
                "recovery_acquisition": recovery_ref if recovering else acquisition_store.acquisition,
            }
            invocation_attempts.append(attempt_event)
            print(json.dumps(attempt_event, sort_keys=True), flush=True)
            attempts.append(
                {
                    "outcome": outcome,
                    "game": _public_selection(selection),
                    "gap": gap,
                }
            )
            current_checkpoint = next_checkpoint
            committed_state = next_state
            if after_checkpoint is not None:
                after_checkpoint(next_checkpoint, attempt_event)
            if gap is not None and gap["reason"] == "cancelled_after_raw_acquisition":
                raise KeyboardInterrupt

        final_index, consumer_validation = _publish_validated_index(
            snapshot, committed_state.sources, bindings
        )
        candidate_pks = {row["game_pk"] for row in snapshot.selections}
        unresolved = sorted(candidate_pks - set(committed_state.sources))
        failed_history: list[dict[str, Any]] = []
        for ordinal, attempt in enumerate(attempts, start=1):
            if attempt.get("outcome") != "gap":
                continue
            game = attempt.get("game", {})
            game_pk = game.get("game_pk") if isinstance(game, Mapping) else None
            failed_history.append(
                {
                    "ordinal": ordinal,
                    "game_pk": game_pk,
                    "gap": attempt.get("gap"),
                    "current_state": (
                        "resolved_by_later_validated_success"
                        if game_pk in committed_state.sources
                        else "unresolved"
                    ),
                }
            )
        receipt = {
            "schema_version": RECEIPT_SCHEMA,
            "mode": "network_acquisition" if run else "offline_cache_replay",
            "training_ready": False,
            "canonical_manifest": snapshot.manifest_binding,
            "parent_source_index": parent_binding,
            "source_index": final_index,
            "checkpoint": current_checkpoint,
            "selection_fingerprint": fingerprint,
            "plan_fingerprint": initial_plan["plan_fingerprint"],
            "recovery_acquisition": recovery_ref,
            "invocation_ordering": initial_plan["invocation_ordering"],
            "selection_scope": initial_plan["selection_scope"],
            "implementation_bindings": bindings,
            "consumer_validation": consumer_validation,
            "request_accounting": {
                "request_cap": limit,
                "selected_game_count": len(selected_pks),
                "new_network_game_requests": len(selected_pks) - int(recovery_ref is not None) if run else 0,
                "offline_cache_replays": len(selected_pks) - int(recovery_ref is not None) if offline else 0,
                "recovered_raw_responses": int(recovery_ref is not None),
                "validated_success_count": len(committed_state.sources),
                "unresolved_performance_game_count": len(unresolved),
                "remaining_after_invocation": len(unresolved),
                "excluded_no_performance_game_count": len(
                    snapshot.excluded_no_performance
                ),
                "unsupported_gap_count": len(snapshot.gaps),
            },
            "validated_game_pks": sorted(committed_state.sources),
            "unresolved_game_pks": unresolved,
            "excluded_no_performance": list(snapshot.excluded_no_performance),
            "unsupported_gaps": list(snapshot.gaps),
            "failed_attempt_history": failed_history,
            "invocation_attempts": invocation_attempts,
            "requested_scope_fully_processed": not unresolved and not snapshot.gaps,
            "limitations": [
                "retrospective retrieval does not prove historical public availability",
                "completion-source success does not establish T18 training readiness",
                "population, period, MLB, and requested historical coverage remain separate",
            ],
        }
        receipt_ref = _write_content_addressed(
            root,
            "training/chronology/completion-history/receipts",
            receipt,
        )
    return {
        "source_index": final_index,
        "receipt": receipt_ref,
        "checkpoint": current_checkpoint,
        "request_accounting": receipt["request_accounting"],
        "consumer_validation": consumer_validation,
        "training_ready": False,
    }


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument(
        "--snapshot-manifest",
        "--manifest",
        dest="snapshot_manifest",
        required=True,
        help="explicit platform-root-relative canonical MiLB manifest",
    )
    parser.add_argument(
        "--snapshot-sha256",
        "--manifest-sha256",
        dest="snapshot_sha256",
        required=True,
        help="independently supplied canonical manifest SHA256",
    )
    parser.add_argument(
        "--limit", type=int, required=True, help="positive cap on selected games in this invocation"
    )
    parser.add_argument("--parent-source-index")
    parser.add_argument("--parent-source-sha256")
    parser.add_argument("--resume-checkpoint")
    parser.add_argument("--resume-sha256")
    parser.add_argument("--recover-acquisition", help="explicit interrupted acquisition record to process first")
    parser.add_argument("--recover-sha256", help="independently captured acquisition SHA256")
    parser.add_argument(
        "--cache-metadata",
        action="append",
        default=[],
        metavar="GAME_PK=PATH",
        help="explicit immutable raw sidecar for an offline selected game",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--run", action="store_true", help="perform admitted bounded requests")
    mode.add_argument("--offline", action="store_true", help="replay only explicit cached responses")
    args = parser.parse_args()
    if (args.parent_source_index is None) != (args.parent_source_sha256 is None):
        parser.error("parent source index requires both path and SHA256")
    if (args.resume_checkpoint is None) != (args.resume_sha256 is None):
        parser.error("resume checkpoint requires both path and SHA256")
    if (args.recover_acquisition is None) != (args.recover_sha256 is None):
        parser.error("recovery acquisition requires both path and SHA256")
    if args.limit < 1:
        parser.error("--limit must be positive")
    if args.cache_metadata and not args.offline:
        parser.error("--cache-metadata requires --offline")
    return args


def main() -> None:
    args = _parse_args()
    common = {
        "snapshot_manifest": args.snapshot_manifest,
        "snapshot_sha256": args.snapshot_sha256,
        "limit": args.limit,
        "parent_source_index": args.parent_source_index,
        "parent_source_sha256": args.parent_source_sha256,
        "resume_checkpoint": args.resume_checkpoint,
        "resume_sha256": args.resume_sha256,
        "recover_acquisition": args.recover_acquisition,
        "recover_sha256": args.recover_sha256,
    }
    if not args.run and not args.offline:
        result = build_plan(args.root, **common)
    else:
        result = execute(
            args.root,
            run=args.run,
            offline=args.offline,
            cache_metadata=tuple(args.cache_metadata),
            **common,
        )
    print(json.dumps(result, sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
