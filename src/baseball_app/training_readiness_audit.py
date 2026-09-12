"""Offline, byte-pinned red-team audit for T18 training readiness.

The audit is intentionally unable to discover a latest artifact or to create readiness
evidence.  Its only data input is an immutable index whose members are all SHA-256 pinned.
"""

from __future__ import annotations

import hashlib
import gzip
import json
from calendar import monthrange
from dataclasses import asdict
from datetime import date
from pathlib import Path
from typing import Any, Literal
from urllib.parse import parse_qs, urlparse

import pyarrow.parquet as pq
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from baseball_core.identity import Affiliation, AffiliationRegistry, stable_internal_id
from baseball_core.contracts import TABLE_CONTRACTS as MLB_CONTRACTS
from baseball_core.milb_replay_compatibility import (
    MiLBReplayCompatibilityError,
    milb_normalizer_sha256,
    project_legacy_ordinary_final_game_rows,
    replay_compatibility_sha256,
)
from baseball_core.paths import contained_path
from baseball_core.storage import ImmutableRawStore
from baseball_forecast.datasets import DatasetContractManifest, load_dataset_contract
from baseball_forecast.acquisition import validate_acquisition_config
from baseball_forecast.evaluation import (
    CohortReadinessManifest,
    Preregistration,
    ReadinessEvidence,
    preregistration_sha256,
)
from baseball_forecast.readiness import TrainingReadinessManifest, build_verified_readiness
from baseball_forecast.annual_rollup import (
    MLB_KEYS as ANNUAL_MLB_KEYS,
    MILB_KEYS as ANNUAL_MILB_KEYS,
    _dedup as annual_dedup,
    _merge_mlb_games,
    _merge_population,
)
from milb_engine.ingest import (
    TABLES as MILB_TABLES,
    _apply_season_outcome_completeness as apply_milb_season_outcome_completeness,
    _coverage as milb_coverage,
    _deduplicate as milb_deduplicate,
    _roster_response_key as milb_roster_response_key,
)
from milb_engine.statsapi_milb import (
    LevelSpec,
    aggregate_player_seasons,
    canonical_level_with_affiliation,
    discover_teams,
    normalize_game as normalize_milb_game,
    normalize_roster,
    resolve_schedule_lifecycles,
    schedule_games as milb_schedule_games,
    union_population,
)
from mlb_engine.game_ingest import (
    TABLE_NAMES as MLB_TABLES,
    _schedule_cutoff_reason,
    _schedule_rank,
)
from mlb_engine.statsapi_games import (
    GameFetch,
    normalize_game as normalize_mlb_game,
    reconcile as reconcile_mlb,
    schedule_games as mlb_schedule_games,
)
from mlb_engine.statsapi_identity import normalize_teams as normalize_identity_teams
from baseball_core.source_registry import validate_registry


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
_DIGEST_PATTERN = r"^[0-9a-f]{64}$"


class TrainingReadinessAuditError(RuntimeError):
    """The audit input is malformed or contradicts pinned evidence."""


class InputReference(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    scope: Literal["platform", "repository"]
    path: str = Field(min_length=1)
    sha256: str = Field(pattern=_DIGEST_PATTERN)

    @model_validator(mode="after")
    def relative(self) -> "InputReference":
        if Path(self.path).is_absolute():
            raise ValueError("indexed paths must be relative to their declared root")
        return self


class TrainingReadinessInputIndex(BaseModel):
    """Exact inputs required to reproduce a published T18 readiness decision."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: Literal["1.0.0"] = "1.0.0"
    task_id: Literal["T18"] = "T18"
    provenance: Literal["real"] = "real"
    preregistration: InputReference
    frozen_t17_handoff: InputReference
    source_registry: InputReference
    acquisition_config: InputReference
    historical_identity_config: InputReference
    readiness_manifest: InputReference
    cohort_manifest: InputReference
    readiness_evidence: InputReference
    annual_manifests: tuple[InputReference, ...]
    feature_manifests: tuple[InputReference, ...]
    label_manifests: tuple[InputReference, ...]
    contract_manifests: tuple[InputReference, ...]
    producing_code: tuple[InputReference, ...]
    validating_code: tuple[InputReference, ...]
    transform_proofs: tuple[InputReference, ...] = ()

    @model_validator(mode="after")
    def complete(self) -> "TrainingReadinessInputIndex":
        named = {
            "preregistration": self.preregistration,
            "frozen_t17_handoff": self.frozen_t17_handoff,
            "source_registry": self.source_registry,
            "acquisition_config": self.acquisition_config,
            "historical_identity_config": self.historical_identity_config,
        }
        if any(ref.scope != "repository" for ref in named.values()):
            raise ValueError("frozen policy and configuration inputs must be repository scoped")
        for name in ("readiness_manifest", "cohort_manifest", "readiness_evidence"):
            if getattr(self, name).scope != "platform":
                raise ValueError("published readiness artifacts must be platform scoped")
        if not self.annual_manifests or not self.contract_manifests:
            raise ValueError("actual readiness requires indexed annual and dataset contracts")
        if not self.feature_manifests or not self.label_manifests:
            raise ValueError("actual readiness requires indexed feature and label manifests")
        all_refs = [
            *named.values(), self.readiness_manifest, self.cohort_manifest,
            self.readiness_evidence, *self.annual_manifests, *self.feature_manifests,
            *self.label_manifests, *self.contract_manifests, *self.producing_code,
            *self.validating_code, *self.transform_proofs,
        ]
        keys = [(ref.scope, ref.path) for ref in all_refs]
        if len(keys) != len(set(keys)):
            raise ValueError("input index contains a duplicate scoped path")
        required_code = {
            "src/baseball_forecast/readiness.py",
            "src/baseball_forecast/datasets.py",
            "src/baseball_forecast/annual_rollup.py",
            "src/baseball_forecast/pipeline.py",
            "src/baseball_forecast/features.py",
            "src/baseball_forecast/labels.py",
            "src/baseball_forecast/snapshot_inputs.py",
            "src/mlb_engine/game_ingest.py",
            "src/mlb_engine/statsapi_games.py",
            "src/baseball_core/contracts.py",
            "src/baseball_core/milb_replay_compatibility.py",
            "src/milb_engine/ingest.py",
            "src/milb_engine/statsapi_milb.py",
            "src/mlb_engine/identity_ingest.py",
            "src/mlb_engine/statsapi_identity.py",
            "src/baseball_core/identity.py",
            "src/baseball_core/storage.py",
        }
        if not required_code <= {ref.path for ref in self.producing_code}:
            raise ValueError("input index omits readiness-producing code")
        required_audit = {
            "src/baseball_app/training_readiness_audit.py",
            "tests/audits/test_training_readiness.py",
        }
        if not required_audit <= {ref.path for ref in self.validating_code}:
            raise ValueError("input index omits readiness-validating code")
        return self


class _DigestCache:
    def __init__(self) -> None:
        self._values: dict[tuple[int, int, int, int], str] = {}

    def file(self, path: Path) -> str:
        stat = path.stat()
        key = (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns)
        cached = self._values.get(key)
        if cached is not None:
            return cached
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        value = digest.hexdigest()
        self._values[key] = value
        return value


class _Context:
    def __init__(self, platform_root: Path, repository_root: Path) -> None:
        self.platform_root = platform_root.resolve(strict=False)
        self.repository_root = repository_root.resolve(strict=False)
        self.digests = _DigestCache()
        self.members: dict[str, dict[str, dict[str, str]]] = {
            "platform": {}, "repository": {}
        }
        self.raw_payloads: dict[str, tuple[Any, bytes]] = {}
        self.checks: list[dict[str, Any]] = []

    def path(self, scope: str, relative: str) -> Path:
        root = self.platform_root if scope == "platform" else self.repository_root
        return contained_path(root, relative)

    def add(self, scope: str, path: Path, *, expected: str | None = None) -> str:
        root = self.platform_root if scope == "platform" else self.repository_root
        resolved = path.resolve(strict=False)
        relative = str(resolved.relative_to(root))
        digest = self.digests.file(resolved)
        if expected is not None and digest != expected:
            raise TrainingReadinessAuditError(f"altered {scope} artifact: {relative}")
        self.members[scope][relative] = {"path": relative, "sha256": digest}
        return digest

    def indexed(self, ref: InputReference) -> Path:
        path = self.path(ref.scope, ref.path)
        if not path.is_file():
            raise FileNotFoundError(f"indexed {ref.scope} artifact is absent: {ref.path}")
        self.add(ref.scope, path, expected=ref.sha256)
        return path

    def check(self, check_id: str, **details: Any) -> None:
        self.checks.append({"check_id": check_id, "outcome": "pass", **details})


def _json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise TrainingReadinessAuditError(f"invalid JSON artifact {path}: {exc}") from exc


def _artifact_path(context: _Context, declared: str) -> Path:
    return context.path("platform", declared)


def _raw_game_rows(payload: bytes) -> list[dict[str, Any]]:
    try:
        document = json.loads(payload)
        dates = document.get("dates", [])
        if not isinstance(dates, list):
            raise TypeError("dates is not a list")
        return [game for day in dates for game in day.get("games", [])]
    except (UnicodeDecodeError, json.JSONDecodeError, AttributeError, TypeError) as exc:
        raise TrainingReadinessAuditError("schedule raw payload is not a StatsAPI schedule response") from exc


def _raw_id(game: dict[str, Any]) -> str:
    value = game.get("gamePk")
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise TrainingReadinessAuditError("schedule game lacks a usable gamePk")
    return str(value)


def _declared_game_ids(value: Any) -> set[str]:
    result: set[str] = set()
    if isinstance(value, list):
        for row in value:
            if isinstance(row, dict):
                candidate = row.get("source_game_id", row.get("game_pk", row.get("gamePk", row.get("game_id"))))
            else:
                candidate = row
            if candidate is not None:
                result.add(str(candidate).rsplit(":", 1)[-1])
    return result


def _verify_raw_lineage(
    context: _Context, store: ImmutableRawStore, lineage: dict[str, Any]
) -> bytes:
    metadata_path = lineage.get("metadata_path")
    if not isinstance(metadata_path, str):
        raise TrainingReadinessAuditError("source lineage lacks metadata_path")
    metadata_file = context.path("platform", metadata_path)
    if not metadata_file.is_file():
        raise FileNotFoundError(f"raw sidecar is absent: {metadata_path}")
    metadata = _json(metadata_file)
    payload_path = metadata.get("payload_path")
    if not isinstance(payload_path, str) or not context.path("platform", payload_path).is_file():
        raise FileNotFoundError(f"raw payload is absent for sidecar: {metadata_path}")
    cached = context.raw_payloads.get(metadata_path)
    if cached is None:
        try:
            artifact = store.load(metadata_path)
            payload = gzip.decompress(context.path("platform", artifact.payload_path).read_bytes())
        except Exception as exc:
            raise TrainingReadinessAuditError(f"raw lineage failed immutable-store validation: {metadata_path}") from exc
        context.raw_payloads[metadata_path] = (artifact, payload)
    else:
        artifact, payload = cached
    declared = asdict(artifact)
    for field, value in declared.items():
        if lineage.get(field) != value:
            raise TrainingReadinessAuditError(f"raw lineage {field} differs from its sidecar")
    if lineage.get("payload_sha256") != artifact.payload_sha256:
        raise TrainingReadinessAuditError("raw lineage payload hash differs from its sidecar")
    context.add("platform", context.path("platform", artifact.metadata_path))
    context.add("platform", context.path("platform", artifact.payload_path))
    return payload


def _read_table(context: _Context, manifest: dict[str, Any], table: str) -> list[dict[str, Any]]:
    artifact = next((row for row in manifest.get("artifacts", ()) if row.get("table") == table), None)
    if artifact is None:
        return []
    path = _artifact_path(context, artifact["path"])
    if not path.is_file():
        raise FileNotFoundError(f"canonical artifact is absent: {artifact['path']}")
    context.add("platform", path, expected=artifact.get("sha256"))
    rows = pq.read_table(path).to_pylist()
    if len(rows) != artifact.get("row_count"):
        raise TrainingReadinessAuditError(f"canonical row count differs: {artifact['path']}")
    return rows if "_empty" not in pq.read_schema(path).names else []


def _statsapi_url(lineage: dict[str, Any], *, path: str) -> dict[str, list[str]]:
    value = lineage.get("request_url")
    parsed = urlparse(value) if isinstance(value, str) else None
    if (parsed is None or parsed.scheme != "https" or parsed.netloc != "statsapi.mlb.com"
            or parsed.path != path):
        raise TrainingReadinessAuditError("raw request URL is outside the admitted StatsAPI scope")
    return parse_qs(parsed.query, keep_blank_values=True)


def _one_query(query: dict[str, list[str]], name: str, expected: str) -> None:
    if query.get(name) != [expected]:
        raise TrainingReadinessAuditError(f"raw request URL has the wrong {name} scope")


def _schedule_scope(
    lineage: dict[str, Any], *, lane: str, start: str, end: str,
) -> int:
    scope = lineage.get("request_scope", {})
    if scope.get("start_date") != start or scope.get("end_date") != end:
        raise TrainingReadinessAuditError("raw schedule request scope differs from the full calendar month")
    query = _statsapi_url(lineage, path="/api/v1/schedule")
    _one_query(query, "startDate", start)
    _one_query(query, "endDate", end)
    _one_query(query, "gameType", "R,F,D,L,W")
    if "teamId" in query or scope.get("team_id") is not None:
        raise TrainingReadinessAuditError("training history schedule is team-filtered")
    if lane == "mlb":
        if scope.get("sport_id") not in (None, 1):
            raise TrainingReadinessAuditError("MLB schedule scope has the wrong sport")
        _one_query(query, "sportId", "1")
        return 1
    sport_id = scope.get("sport_id")
    if type(sport_id) is not int:
        raise TrainingReadinessAuditError("MiLB raw schedule scope lacks an admitted sport_id")
    _one_query(query, "sportId", str(sport_id))
    if scope.get("team_ids") not in (None, []):
        raise TrainingReadinessAuditError("MiLB training schedule is team-filtered")
    return sport_id


def _encoded_rows(rows: list[dict[str, Any]]) -> bytes:
    return json.dumps(rows, sort_keys=True, separators=(",", ":"), default=str).encode()


def _without_null_fields(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: _without_null_fields(item) for key, item in value.items()
            if item is not None
        }
    if isinstance(value, list):
        return [_without_null_fields(item) for item in value]
    return value


def _compare_replayed_tables(
    context: _Context, manifest: dict[str, Any], replayed: dict[str, list[dict[str, Any]]],
    tables: tuple[str, ...], *, milb_game_replay: bool = False,
) -> None:
    artifacts = {row.get("table"): row for row in manifest.get("artifacts", ()) if row.get("table")}
    missing = set(tables) - set(artifacts)
    if missing:
        raise TrainingReadinessAuditError("canonical snapshot omits replayable table(s): " + ",".join(sorted(missing)))
    for table in tables:
        artifact = artifacts[table]
        path = _artifact_path(context, artifact["path"])
        published = _read_table(context, manifest, table)
        schema = pq.read_schema(path)
        if "_empty" in schema.names and replayed[table]:
            raise TrainingReadinessAuditError(f"canonical {table} is empty but raw replay is not")
        expected = [] if "_empty" in schema.names else replayed[table]
        if milb_game_replay and table == "game" and "_empty" not in schema.names:
            try:
                projection = project_legacy_ordinary_final_game_rows(
                    snapshot_dir=path.parent,
                    canonical_schema=schema,
                    canonical_rows=published,
                    replayed_rows=expected,
                    manifest=manifest,
                )
            except MiLBReplayCompatibilityError as exc:
                raise TrainingReadinessAuditError(str(exc)) from exc
            if projection is not None:
                expected = list(projection.rows)
        # The bounded 1.0.0 MiLB pilot predates the derived population boolean.  It is
        # safe to project only its all-false value: membership and every source value
        # remain compared, while populated values and every other added field remain
        # mandatory.  In particular, this cannot hide pitcher-charge columns.
        if (table == "population" and manifest.get("schema_version") == "1.0.0"
                and "has_primitive_result" not in schema.names
                and all(row.get("has_primitive_result") in (None, False) for row in expected)):
            expected = [
                {key: value for key, value in row.items() if key != "has_primitive_result"}
                for row in expected
            ]
        if _encoded_rows(_without_null_fields(published)) != _encoded_rows(_without_null_fields(expected)):
            raise TrainingReadinessAuditError(f"canonical {table} differs from raw-source normalization replay")


def _replay_mlb(
    context: _Context, manifest: dict[str, Any],
    hits: dict[str, list[tuple[dict[str, Any], dict[str, Any]]]],
    effective_games: dict[str, dict[str, Any]], lineage_by_metadata: dict[str, dict[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    payloads: dict[tuple[str, str], tuple[dict[str, Any], dict[str, Any]]] = {}
    for metadata_path, lineage in lineage_by_metadata.items():
        kind = lineage.get("kind")
        if kind not in {"live", "boxscore"}:
            continue
        game_pk = lineage.get("request_scope", {}).get("game_pk")
        if type(game_pk) is not int:
            raise TrainingReadinessAuditError(f"raw {kind} lineage lacks one game_pk")
        path = (f"/api/v1.1/game/{game_pk}/feed/live" if kind == "live"
                else f"/api/v1/game/{game_pk}/boxscore")
        _statsapi_url(lineage, path=path)
        key = (str(game_pk), str(kind))
        if key in payloads:
            raise TrainingReadinessAuditError(f"duplicate raw {kind} response for game {game_pk}")
        payload = context.raw_payloads[metadata_path][1]
        try:
            document = json.loads(payload)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise TrainingReadinessAuditError(f"raw {kind} response is not JSON") from exc
        payloads[key] = (lineage, document)

    records = {name: [] for name in MLB_TABLES}
    for game_id in sorted(effective_games, key=int):
        live = payloads.get((game_id, "live"))
        box = payloads.get((game_id, "boxscore"))
        if live is None or box is None:
            raise TrainingReadinessAuditError(f"scheduled game {game_id} lacks raw live/boxscore proof")
        game_hits = hits[game_id]
        normalized = normalize_mlb_game(
            effective_games[game_id],
            GameFetch(
                game_pk=int(game_id),
                schedule_artifacts=tuple(lineage for _, lineage in game_hits),
                live_artifact=live[0], boxscore_artifact=box[0],
                live=live[1], boxscore=box[1],
            ),
        )
        for table in MLB_TABLES:
            records[table].extend(normalized[table])
    for table in MLB_TABLES:
        unique: dict[tuple[Any, ...], dict[str, Any]] = {}
        for row in records[table]:
            key = tuple(row[column] for column in MLB_CONTRACTS[table].unique)
            if key in unique and unique[key] != row:
                raise TrainingReadinessAuditError(f"raw normalization has conflicting duplicate {table} row")
            unique[key] = row
        records[table] = [unique[key] for key in sorted(unique)]
    mismatches = reconcile_mlb(records)
    if mismatches:
        raise TrainingReadinessAuditError("raw MLB normalization replay has reconciliation mismatches")
    _compare_replayed_tables(context, manifest, records, MLB_TABLES)
    return records


def _identity_config(context: _Context, season: int) -> tuple[dict[str, Any], tuple[LevelSpec, ...]]:
    historical_path = context.path("repository", "config/identity_mappings.t18.v1.json")
    modern_path = context.path("repository", "config/identity_mappings.json")
    if not historical_path.is_file() or not modern_path.is_file():
        raise FileNotFoundError("identity source transformation configuration is absent")
    historical = _json(historical_path)
    modern = _json(modern_path)
    context.add("repository", historical_path)
    modern_sha = context.add("repository", modern_path)
    if historical.get("base_identity_sha256") != modern_sha:
        raise TrainingReadinessAuditError("historical identity mapping does not bind the modern base mapping")
    config = historical if season <= 2020 else modern
    specs = tuple(
        LevelSpec(int(row["sport_id"]), str(row["level_id"]))
        for row in config.get("sports", ()) if row.get("level_id") != "MLB"
    )
    expected = {11, 12, 13, 14, 16} | ({15} if season <= 2020 else set())
    if {row.sport_id for row in specs} != expected:
        raise TrainingReadinessAuditError("identity mapping lacks the season's complete MiLB sport set")
    return config, specs


def _verify_identity(
    context: _Context, identity_path: Path, *, expected_sha256: str, season: int,
) -> dict[str, Any]:
    context.add("platform", identity_path, expected=expected_sha256)
    identity = _json(identity_path)
    if (identity.get("provenance") != "real" or identity.get("source_id") != "mlb_statsapi"
            or identity.get("target_season") != season):
        raise TrainingReadinessAuditError("dated identity manifest has contradictory scope or provenance")
    config, level_specs = _identity_config(context, season)
    artifacts: dict[str, dict[str, Any]] = {}
    for artifact in identity.get("artifacts", ()):
        artifact_path = context.path("platform", artifact["path"])
        if not artifact_path.is_file():
            raise FileNotFoundError(f"dated identity artifact is absent: {artifact['path']}")
        context.add("platform", artifact_path, expected=artifact["sha256"])
        artifacts[Path(artifact["path"]).name] = artifact
    required = {"organizations.json", "teams.json", "affiliations.json"}
    if not required <= set(artifacts):
        raise TrainingReadinessAuditError("dated identity omits canonical organization/team/affiliation artifacts")
    raw_artifacts = identity.get("raw_artifacts")
    if not isinstance(raw_artifacts, list) or not raw_artifacts:
        raise TrainingReadinessAuditError("dated identity lacks immutable raw transformation inputs")
    store = ImmutableRawStore(context.platform_root)
    normalized_affiliations: set[tuple[str, str, str, str, str]] = set()
    normalized_teams: set[str] = set()
    normalized_orgs: set[str] = set()
    external_teams: set[int] = set()
    roster_teams: set[int] = set()
    transaction_windows: set[tuple[str, str]] = set()
    observed_sports: set[int] = set()
    team_requests: set[tuple[int, int]] = set()
    for raw in raw_artifacts:
        payload = _verify_raw_lineage(context, store, raw)
        parsed = urlparse(str(raw.get("request_url", "")))
        query = parse_qs(parsed.query)
        if parsed.netloc != "statsapi.mlb.com":
            raise TrainingReadinessAuditError("identity raw request is outside StatsAPI")
        if parsed.path.startswith("/api/v1/teams/") and parsed.path.endswith("/roster"):
            try:
                external = int(parsed.path.split("/")[4])
            except (ValueError, IndexError) as exc:
                raise TrainingReadinessAuditError("identity roster request has an invalid team path") from exc
            _one_query(query, "season", str(season))
            _one_query(query, "rosterType", "fullSeason")
            roster_teams.add(external)
            continue
        if parsed.path == "/api/v1/transactions":
            try:
                start, end = query["startDate"][0], query["endDate"][0]
                start_date, end_date = date.fromisoformat(start), date.fromisoformat(end)
            except (KeyError, ValueError, IndexError) as exc:
                raise TrainingReadinessAuditError("identity transaction request lacks a dated window") from exc
            if start_date.year != season or end_date.year != season or start_date > end_date:
                raise TrainingReadinessAuditError("identity transaction request is outside its target season")
            transaction_windows.add((start, end))
            continue
        if parsed.path != "/api/v1/teams":
            raise TrainingReadinessAuditError("identity raw request uses an unexpected endpoint")
        if query.get("hydrate") != ["venue,league,division"]:
            raise TrainingReadinessAuditError("identity team enumeration lacks the accepted hydrate scope")
        try:
            raw_season = int(query["season"][0])
            sport_id = int(query["sportId"][0])
        except (KeyError, ValueError, IndexError) as exc:
            raise TrainingReadinessAuditError("identity teams request lacks exact season/sport scope") from exc
        if raw_season != season:
            raise TrainingReadinessAuditError("identity teams request is outside its target season")
        level_by_sport = {int(row["sport_id"]): str(row["level_id"]) for row in config["sports"]}
        if sport_id not in level_by_sport:
            raise TrainingReadinessAuditError("identity teams request uses an unconfigured sport")
        request_key = (raw_season, sport_id)
        if request_key in team_requests:
            raise TrainingReadinessAuditError("identity contains duplicate team enumeration responses")
        team_requests.add(request_key)
        observed_sports.add(sport_id)
        batch = normalize_identity_teams(
            payload, season=season, level_id=level_by_sport[sport_id],
            source_revision=str(raw["source_revision"]),
        )
        normalized_orgs.update(row.organization_id for row in batch.organizations)
        normalized_teams.update(row.team_id for row in batch.teams)
        document = json.loads(payload)
        external_teams.update(
            int(row["id"]) for row in document.get("teams", ())
            if type(row.get("id")) is int and stable_internal_id("team", "mlb_statsapi", row["id"]) in normalized_teams
        )
        normalized_affiliations.update(
            (row.team_id, row.organization_id, row.level_id,
             row.valid_from.isoformat(), row.valid_through.isoformat())
            for row in batch.affiliations
        )
    expected_sports = {1, *(row.sport_id for row in level_specs)}
    if observed_sports != expected_sports:
        raise TrainingReadinessAuditError("identity raw enumeration omits a required season sport")
    if roster_teams != external_teams:
        raise TrainingReadinessAuditError("identity raw rosters do not cover every source-enumerated team")
    expected_transaction_windows = {
        (f"{season}-{month:02d}-01", f"{season}-{month:02d}-{monthrange(season, month)[1]:02d}")
        for month in range(1, 13)
    }
    if transaction_windows != expected_transaction_windows:
        raise TrainingReadinessAuditError("identity raw transactions do not cover every calendar month")

    affiliations = _json(context.path("platform", artifacts["affiliations.json"]["path"]))
    active = [row for row in affiliations
              if date.fromisoformat(str(row["valid_from"])[:10]) <= date(season, 12, 31)
              and date.fromisoformat(str(row["valid_through"])[:10]) >= date(season, 1, 1)]
    published_affiliations = {
        (str(row["team_id"]), str(row["organization_id"]), str(row["level_id"]),
         str(row["valid_from"])[:10], str(row["valid_through"])[:10]) for row in active
    }
    if published_affiliations != normalized_affiliations:
        raise TrainingReadinessAuditError("canonical identity affiliations differ from raw team normalization")
    teams = _json(context.path("platform", artifacts["teams.json"]["path"]))
    active_team_ids = {str(row["team_id"]) for row in teams
                       if date.fromisoformat(str(row["valid_from"])[:10]) <= date(season, 12, 31)
                       and date.fromisoformat(str(row["valid_through"])[:10]) >= date(season, 1, 1)}
    if active_team_ids != normalized_teams:
        raise TrainingReadinessAuditError("canonical identity teams differ from raw team enumeration")
    organizations = _json(context.path("platform", artifacts["organizations.json"]["path"]))
    active_org_ids = {str(row["organization_id"]) for row in organizations
                      if date.fromisoformat(str(row["valid_from"])[:10]) <= date(season, 12, 31)
                      and date.fromisoformat(str(row["valid_through"])[:10]) >= date(season, 1, 1)}
    if active_org_ids != normalized_orgs:
        raise TrainingReadinessAuditError("canonical organizations differ from raw MLB enumeration")
    registry = AffiliationRegistry(Affiliation.model_validate(row) for row in active)
    return {
        "affiliations": active, "registry": registry, "organization_ids": active_org_ids,
        "level_specs": level_specs, "milb_sports": {row.sport_id for row in level_specs},
        "team_ids": normalized_teams, "organization_count": len(normalized_orgs),
    }


def _replay_milb(
    context: _Context, manifest: dict[str, Any],
    hits: dict[str, list[tuple[dict[str, Any], dict[str, Any]]]],
    effective_games: dict[str, dict[str, Any]], lineage_by_metadata: dict[str, dict[str, Any]],
    *, identity: dict[str, Any], season: int, expected_end: str,
) -> dict[str, list[dict[str, Any]]]:
    scope = manifest.get("request_scope", {})
    no_play = any(row.get("season") == season and row.get("state") == "structurally_unavailable"
                  for row in manifest.get("no_play_periods", ()))
    include_rosters = scope.get("include_rosters")
    if (set(scope.get("sport_ids") or ()) != identity["milb_sports"]
            or scope.get("team_ids") is not None or scope.get("game_pks") is not None
            or type(include_rosters) is not bool or (not no_play and include_rosters is not True)):
        raise TrainingReadinessAuditError("MiLB snapshot is not an unfiltered full-sport roster scope")
    records = {name: [] for name in MILB_TABLES}
    team_index: dict[str, dict[str, Any]] = {}
    boxes: dict[str, tuple[dict[str, Any], bytes]] = {}
    rosters: list[tuple[dict[str, Any], bytes]] = []
    roster_responses: set[tuple[int, str, str | None, str | None]] = set()
    observed_team_sports: set[int] = set()
    for metadata_path, lineage in lineage_by_metadata.items():
        kind = lineage.get("kind")
        payload = context.raw_payloads[metadata_path][1]
        request = lineage.get("request_scope", {})
        if kind == "teams":
            sport_id = request.get("sport_id")
            if request.get("season") != season or sport_id not in identity["milb_sports"]:
                raise TrainingReadinessAuditError("MiLB team enumeration has the wrong season/sport scope")
            query = _statsapi_url(lineage, path="/api/v1/teams")
            _one_query(query, "season", str(season))
            _one_query(query, "sportId", str(sport_id))
            if sport_id in observed_team_sports:
                raise TrainingReadinessAuditError("MiLB snapshot duplicates a team enumeration sport")
            observed_team_sports.add(sport_id)
            discovered, quarantine = discover_teams(
                payload, season=season, sport_id=sport_id,
                observed_on=date.fromisoformat(expected_end),
                affiliation_registry=identity["registry"],
                known_organization_ids=identity["organization_ids"],
                level_specs=identity["level_specs"],
            )
            if quarantine:
                raise TrainingReadinessAuditError("raw MiLB team normalization has unresolved identity rows")
            for team in discovered:
                prior = team_index.get(team["source_team_id"])
                if prior is not None and prior != team:
                    raise TrainingReadinessAuditError("raw MiLB team enumeration conflicts")
                team_index[team["source_team_id"]] = team
                records["team"].append(team)
        elif kind == "roster":
            source_team = request.get("source_team_id")
            if request.get("season") != season or type(source_team) is not int:
                raise TrainingReadinessAuditError("MiLB roster raw scope is contradictory")
            query = _statsapi_url(lineage, path=f"/api/v1/teams/{source_team}/roster")
            _one_query(query, "season", str(season))
            rosters.append((lineage, payload))
        elif kind == "boxscore":
            game_pk = request.get("game_pk")
            if type(game_pk) is not int:
                raise TrainingReadinessAuditError("MiLB boxscore raw scope lacks game_pk")
            _statsapi_url(lineage, path=f"/api/v1/game/{game_pk}/boxscore")
            if str(game_pk) in boxes:
                raise TrainingReadinessAuditError("duplicate MiLB boxscore response")
            boxes[str(game_pk)] = (lineage, payload)
    if observed_team_sports != identity["milb_sports"]:
        raise TrainingReadinessAuditError("MiLB raw team enumeration omits a required sport")
    records["team"] = milb_deduplicate(records["team"], ("team_id", "season"), "team")
    roster_team_ids = {str(row[0]["request_scope"]["source_team_id"]) for row in rosters}
    if not no_play and set(team_index) != roster_team_ids:
        raise TrainingReadinessAuditError("MiLB roster responses do not cover every source-enumerated team")
    for lineage, payload in rosters:
        external = str(lineage["request_scope"]["source_team_id"])
        roster_observed_on = date.fromisoformat(expected_end)
        roster, quarantine = normalize_roster(
            payload, team=team_index[external], season=season,
            observed_on=roster_observed_on,
            affiliation_registry=identity["registry"], artifact=lineage,
        )
        if quarantine:
            raise TrainingReadinessAuditError("raw MiLB roster normalization has quarantine rows")
        records["population"].extend(roster)
        roster_response = milb_roster_response_key(
            team=team_index[external], season=season, observed_on=roster_observed_on,
            affiliation_registry=identity["registry"],
        )
        if roster_response is None:
            raise TrainingReadinessAuditError("raw MiLB roster response lacks dated affiliation evidence")
        roster_responses.add(roster_response)
    for game_id in sorted(effective_games, key=int):
        box = boxes.get(game_id)
        if box is None:
            raise TrainingReadinessAuditError(f"scheduled MiLB game {game_id} lacks raw boxscore proof")
        normalized = normalize_milb_game(
            effective_games[game_id], box[1], team_index=team_index,
            affiliation_registry=identity["registry"], artifact=box[0],
        )
        if normalized["quarantine"]:
            raise TrainingReadinessAuditError("raw MiLB game normalization has quarantine rows")
        if any(row.get("is_partial") for row in normalized["game"]):
            raise TrainingReadinessAuditError("raw MiLB game is incomplete")
        for table in ("game", "team_game", "player_game_batting", "player_game_pitching"):
            records[table].extend(normalized[table])
        records["population"].extend(normalized["population"])
    keys = {
        "game": ("game_id",), "team_game": ("game_id", "team_id"),
        "player_game_batting": ("game_id", "person_id", "team_id"),
        "player_game_pitching": ("game_id", "person_id", "team_id"),
    }
    for table, unique in keys.items():
        records[table] = milb_deduplicate(records[table], unique, table)
    records["population"] = union_population(records["population"])
    records["player_season_batting"] = aggregate_player_seasons(records["player_game_batting"], kind="batting")
    records["player_season_pitching"] = aggregate_player_seasons(records["player_game_pitching"], kind="pitching")
    requested_levels = {row.canonical_level for row in identity["level_specs"]
                        if row.sport_id in identity["milb_sports"] and row.canonical_level != "Rookie"}
    if 16 in identity["milb_sports"]:
        requested_levels.update({"Complex", "DSL"})
    start_value, end_value = scope.get("start_date"), scope.get("end_date")
    coverage = milb_coverage(
        seasons=(season,), teams=records["team"], games=records["game"],
        team_games=records["team_game"], roster_responses=roster_responses,
        scheduled_games=list(effective_games.values()), requested_levels=requested_levels,
        quarantine=[], include_rosters=include_rosters,
        start_date=date.fromisoformat(start_value) if isinstance(start_value, str) else None,
        end_date=date.fromisoformat(end_value) if isinstance(end_value, str) else None,
        cutoff=date.fromisoformat(str(scope.get("cutoff", f"{season}-12-31"))),
        affiliation_registry=identity["registry"],
    )
    apply_milb_season_outcome_completeness(records=records, coverage=coverage)
    coverage_artifact = next((row for row in manifest.get("artifacts", ())
                              if str(row.get("path", "")).endswith("coverage.json")), None)
    if coverage_artifact is None:
        raise TrainingReadinessAuditError("MiLB snapshot lacks replayable coverage evidence")
    published_coverage = _json(_artifact_path(context, coverage_artifact["path"]))
    replayed_coverage = coverage
    legacy_counters = {
        "unexpected_observed_team_game_count", "missing_canonical_game_count",
        "unresolved_expected_team_game_count",
    }
    if (manifest.get("schema_version") == "1.0.0"
            and all(not legacy_counters.intersection(row) for row in published_coverage)
            and all(all(row.get(field, 0) == 0 for field in legacy_counters) for row in coverage)):
        replayed_coverage = [
            {key: value for key, value in row.items() if key not in legacy_counters}
            for row in coverage
        ]
    if (_encoded_rows(_without_null_fields(published_coverage))
            != _encoded_rows(_without_null_fields(replayed_coverage))):
        raise TrainingReadinessAuditError("MiLB canonical coverage differs from raw-source replay")
    _compare_replayed_tables(
        context, manifest, records, MILB_TABLES, milb_game_replay=True
    )
    return records


def _replay_annual(
    context: _Context, annual: dict[str, Any], *, lane: str, season: int,
    snapshot_ids: list[str], identity: dict[str, Any],
) -> None:
    keys = ANNUAL_MLB_KEYS if lane == "mlb" else ANNUAL_MILB_KEYS
    monthly_roots = [context.path("platform", Path(lane) / "snapshots" / value) for value in snapshot_ids]
    all_games = []
    for root in monthly_roots:
        path = root / "game.parquet"
        if "_empty" not in pq.read_schema(path).names:
            all_games.extend(pq.read_table(path).to_pylist())
    regular_dates = {
        str(row["game_id"]): date.fromisoformat(str(row["official_date"])[:10])
        for row in all_games if row.get("game_type", "R") == "R"
    }
    replayed: dict[str, list[dict[str, Any]]] = {}
    for table, table_keys in keys.items():
        rows = []
        for root in monthly_roots:
            path = root / f"{table}.parquet"
            if path.is_file() and "_empty" not in pq.read_schema(path).names:
                rows.extend(pq.read_table(path).to_pylist())
        if lane == "mlb" and table == "game":
            rows = _merge_mlb_games(context.platform_root, rows)
        elif table == "population":
            rows = _merge_population(rows)
        else:
            rows = annual_dedup(rows, table_keys, table)
        if table == "plate_appearance" and rows:
            columns = sorted({key for row in rows for key in row})
            rows = [{key: row.get(key) for key in columns} for row in rows]
        replayed[table] = rows
    _compare_replayed_tables(context, annual, replayed, tuple(keys))
    if annual.get("regular_season_game_count") != len(regular_dates):
        raise TrainingReadinessAuditError("annual regular-season count differs from monthly canonical replay")
    team_rows = replayed.get("team_game", ())
    regular_team_ids = {str(row["team_id"]) for row in team_rows if str(row["game_id"]) in regular_dates}
    if annual.get("regular_season_team_count") != len(regular_team_ids):
        raise TrainingReadinessAuditError("annual regular-season team count differs from monthly replay")
    organizations = set()
    for row in team_rows:
        game_id = str(row["game_id"])
        if game_id not in regular_dates:
            continue
        affiliation = identity["registry"].at(str(row["team_id"]), regular_dates[game_id])
        if affiliation is None:
            raise TrainingReadinessAuditError("annual team row lacks raw-verified dated affiliation")
        organizations.add(affiliation.organization_id)
    if len(organizations) != annual.get("organization_count"):
        raise TrainingReadinessAuditError("annual organization count differs from replayed dated identities")


def _verify_milb_collection_manifest(
    context: _Context, *, path: Path, expected_sha256: str, season: int, month: int,
    identity: dict[str, Any],
) -> dict[str, Any]:
    context.add("platform", path, expected=expected_sha256)
    manifest = _json(path)
    if (manifest.get("provenance") != "real" or manifest.get("source_id") != "mlb_statsapi"
            or manifest.get("snapshot_id") != path.parent.name):
        raise TrainingReadinessAuditError("monthly MiLB source manifest has contradictory identity")
    for artifact in manifest.get("artifacts", ()):
        target = context.path("platform", artifact["path"])
        if not target.is_file():
            raise FileNotFoundError(f"monthly MiLB artifact is absent: {artifact['path']}")
        context.add("platform", target, expected=artifact["sha256"])
    start = f"{season}-{month:02d}-01"
    end = f"{season}-{month:02d}-{monthrange(season, month)[1]:02d}"
    scope = manifest.get("request_scope", {})
    if (scope.get("seasons") != [season] or scope.get("start_date") != start
            or scope.get("end_date") != end or scope.get("cutoff") != f"{season}-12-31"
            or set(scope.get("sport_ids") or ()) != identity["milb_sports"]
            or scope.get("team_ids") is not None or scope.get("game_pks") is not None
            or scope.get("include_rosters") is not True):
        raise TrainingReadinessAuditError("monthly MiLB source manifest has the wrong universal scope")
    windows = {(row.get("start_date"), row.get("end_date"))
               for row in manifest.get("schedule_windows", ())}
    if windows != {(start, end)}:
        raise TrainingReadinessAuditError("monthly MiLB source manifest has the wrong schedule window")
    store = ImmutableRawStore(context.platform_root)
    sports, team_sports = set(), set()
    variants: dict[int, list[tuple[dict[str, Any], dict[str, Any]]]] = {}
    raw_metadata = set()
    schedule_metadata = set()
    for lineage in manifest.get("source_lineages", ()):
        payload = _verify_raw_lineage(context, store, lineage)
        raw_metadata.add(lineage["metadata_path"])
        kind, scope = lineage.get("kind"), lineage.get("request_scope", {})
        if kind == "schedule":
            schedule_metadata.add(lineage["metadata_path"])
            sport_id = _schedule_scope(lineage, lane="milb", start=start, end=end)
            sports.add(sport_id)
            rows = milb_schedule_games(payload, expected_start=date.fromisoformat(start),
                                       expected_end=date.fromisoformat(end), sport_id=sport_id)
            variants.setdefault(sport_id, []).extend((dict(row), lineage) for row in rows)
        elif kind == "teams":
            sport_id = scope.get("sport_id")
            if scope.get("season") != season or sport_id not in identity["milb_sports"]:
                raise TrainingReadinessAuditError("monthly MiLB team enumeration has wrong scope")
            query = _statsapi_url(lineage, path="/api/v1/teams")
            _one_query(query, "season", str(season))
            _one_query(query, "sportId", str(sport_id))
            team_sports.add(sport_id)
    if sports != identity["milb_sports"] or team_sports != identity["milb_sports"]:
        raise TrainingReadinessAuditError("monthly MiLB collection omits a required sport")
    cutoff = date.fromisoformat(str(manifest.get("request_scope", {}).get("cutoff", f"{season}-12-31")))
    pending = []
    for sport_id in sorted(variants):
        resolution = resolve_schedule_lifecycles(
            variants[sport_id], requested_end=date.fromisoformat(end), outcome_cutoff=cutoff,
        )
        pending.extend(resolution.pending)
    declared = manifest.get("lifecycle_pending", [])
    if _encoded_rows(sorted(declared, key=lambda row: row["game_pk"])) != _encoded_rows(
        sorted(pending, key=lambda row: row["game_pk"])
    ):
        raise TrainingReadinessAuditError("monthly MiLB lifecycle pending inventory differs from raw schedules")
    if manifest.get("lifecycle_pending_count", 0) != len(pending):
        raise TrainingReadinessAuditError("monthly MiLB lifecycle pending count differs")
    expected_completeness = "incomplete" if pending else "complete"
    if manifest.get("completeness_status") != expected_completeness:
        raise TrainingReadinessAuditError("monthly MiLB completeness state differs from raw lifecycle evidence")
    if manifest.get("incomplete_count", 0) or manifest.get("quarantine_count", 0):
        raise TrainingReadinessAuditError("monthly MiLB source collection has non-lifecycle gaps")
    return {"manifest": manifest, "pending": pending, "raw_metadata": raw_metadata,
            "schedule_metadata": schedule_metadata}


def _verify_full_season_milb_snapshot(
    context: _Context, *, path: Path, expected_sha256: str, season: int,
    identity: dict[str, Any],
) -> dict[str, Any]:
    context.add("platform", path, expected=expected_sha256)
    manifest = _json(path)
    if (manifest.get("provenance") != "real" or manifest.get("source_id") != "mlb_statsapi"
            or manifest.get("snapshot_id") != path.parent.name):
        raise TrainingReadinessAuditError("full-season MiLB snapshot has contradictory identity")
    scope = manifest.get("request_scope", {})
    if (scope.get("seasons") != [season] or scope.get("start_date") is not None
            or scope.get("end_date") is not None or scope.get("cutoff") != f"{season}-12-31"
            or set(scope.get("sport_ids") or ()) != identity["milb_sports"]
            or scope.get("team_ids") is not None or scope.get("game_pks") is not None
            or scope.get("include_rosters") is not True):
        raise TrainingReadinessAuditError("full-season MiLB snapshot has the wrong universal scope")
    for artifact in manifest.get("artifacts", ()):
        target = context.path("platform", artifact["path"])
        if not target.is_file():
            raise FileNotFoundError(f"full-season MiLB artifact is absent: {artifact['path']}")
        context.add("platform", target, expected=artifact["sha256"])
    store = ImmutableRawStore(context.platform_root)
    lineages, team_sports = {}, set()
    variants: dict[int, list[tuple[dict[str, Any], dict[str, Any]]]] = {}
    windows: set[tuple[int, str, str]] = set()
    for lineage in manifest.get("source_lineages", ()):
        payload = _verify_raw_lineage(context, store, lineage)
        lineages[lineage["metadata_path"]] = lineage
        kind, scope = lineage.get("kind"), lineage.get("request_scope", {})
        if kind == "teams":
            sport_id = scope.get("sport_id")
            if scope.get("season") != season or sport_id not in identity["milb_sports"]:
                raise TrainingReadinessAuditError("full-season MiLB team enumeration has wrong scope")
            query = _statsapi_url(lineage, path="/api/v1/teams")
            _one_query(query, "season", str(season))
            _one_query(query, "sportId", str(sport_id))
            team_sports.add(sport_id)
        elif kind == "schedule":
            sport_id = scope.get("sport_id")
            start, end = scope.get("start_date"), scope.get("end_date")
            if (sport_id not in identity["milb_sports"] or not isinstance(start, str)
                    or not isinstance(end, str)):
                raise TrainingReadinessAuditError("full-season MiLB schedule lacks exact scope")
            _schedule_scope(lineage, lane="milb", start=start, end=end)
            start_date, end_date = date.fromisoformat(start), date.fromisoformat(end)
            if start_date.year != season or end_date.year != season or start_date.day != 1:
                raise TrainingReadinessAuditError("full-season MiLB schedule window is not a season month")
            windows.add((sport_id, start, end))
            rows = milb_schedule_games(payload, expected_start=start_date, expected_end=end_date,
                                       sport_id=sport_id)
            variants.setdefault(sport_id, []).extend((dict(row), lineage) for row in rows)
    expected_windows = {
        (sport, f"{season}-{month:02d}-01",
         f"{season}-{month:02d}-{monthrange(season, month)[1]:02d}")
        for sport in identity["milb_sports"] for month in range(1, 13)
    }
    if windows != expected_windows or team_sports != identity["milb_sports"]:
        raise TrainingReadinessAuditError("full-season MiLB raw collection omits a sport-month")
    cutoff = date.fromisoformat(str(manifest.get("request_scope", {}).get("cutoff", f"{season}-12-31")))
    hits, effective, pending = {}, {}, []
    for sport_id in sorted(variants):
        resolution = resolve_schedule_lifecycles(
            variants[sport_id], requested_end=date(season, 12, 31), outcome_cutoff=cutoff,
        )
        pending.extend(resolution.pending)
        for choice in resolution.selected:
            game_id = str(choice.game["gamePk"])
            effective[game_id] = dict(choice.game)
            hits[game_id] = [(dict(choice.game), ref) for ref in choice.source_refs]
    if pending or manifest.get("lifecycle_pending_count", 0) or manifest.get("lifecycle_pending", []):
        raise TrainingReadinessAuditError("full-season MiLB snapshot retains unresolved lifecycle pending games")
    if (manifest.get("completeness_status") != "complete"
            or manifest.get("incomplete_count", 0) or manifest.get("quarantine_count", 0)
            or manifest.get("mismatch_count", 0)):
        raise TrainingReadinessAuditError("full-season MiLB snapshot retains incomplete/quarantine/mismatch rows")
    _replay_milb(context, manifest, hits, effective, lineages, identity=identity,
                 season=season, expected_end=f"{season}-12-31")
    games = _read_table(context, manifest, "game")
    return {"manifest": manifest, "game_ids": {str(row["game_id"]) for row in games},
            "raw_metadata": set(lineages)}


def _verify_milb_pending_resolutions(
    pending_by_observation: dict[tuple[int, int], dict[str, Any]],
    resolutions: list[dict[str, Any]] | tuple[dict[str, Any], ...],
    *, full_game_ids: set[str], full_raw_metadata: set[str],
) -> None:
    resolution_keys = [(int(row.get("month", -1)), int(row.get("game_pk", -1)))
                       for row in resolutions]
    if (len(resolution_keys) != len(set(resolution_keys))
            or set(resolution_keys) != set(pending_by_observation)):
        raise TrainingReadinessAuditError("MiLB annual pending resolutions do not exactly cover monthly pending games")
    for row in resolutions:
        game_pk = int(row["game_pk"])
        source = pending_by_observation[(int(row["month"]), game_pk)]
        if (row.get("reason") != source.get("reason")
                or row.get("expected_successor_at") != source.get("expected_successor_at")
                or row.get("source_refs") != source.get("source_refs")):
            raise TrainingReadinessAuditError("MiLB pending resolution rewrites its monthly source evidence")
        resolution = row.get("resolution", {})
        if resolution.get("state") == "annual_final":
            if resolution.get("game_id") not in full_game_ids:
                raise TrainingReadinessAuditError("MiLB pending final is absent from full-season canonical games")
        elif resolution.get("state") == "source_justified_exclusion":
            refs = resolution.get("source_refs")
            if (not resolution.get("reason") or not isinstance(refs, list) or not refs
                    or any(ref.get("metadata_path") not in full_raw_metadata for ref in refs)):
                raise TrainingReadinessAuditError("MiLB pending exclusion lacks full-season raw source proof")
        else:
            raise TrainingReadinessAuditError("MiLB pending resolution has an unknown state")


def _verify_milb_annual_assembly(
    context: _Context, annual: dict[str, Any], *, season: int, identity: dict[str, Any],
) -> dict[str, int]:
    if annual.get("assembly_method") != "milb_full_season_replay_v1":
        raise TrainingReadinessAuditError("MiLB annual history lacks the accepted full-season assembly method")
    records = annual.get("monthly_acquisition_records", ())
    sources = annual.get("monthly_source_manifests", ())
    if ([row.get("month") for row in records] != list(range(1, 13))
            or [row.get("month") for row in sources] != list(range(1, 13))):
        raise TrainingReadinessAuditError("MiLB annual assembly lacks ordered monthly record/source bindings")
    if (len(set(annual.get("monthly_snapshot_ids", ()))) != 12
            or len(set(annual.get("monthly_manifest_sha256s", ()))) != 12):
        raise TrainingReadinessAuditError("MiLB annual assembly does not bind 12 distinct monthly sources")
    pending_by_observation: dict[tuple[int, int], dict[str, Any]] = {}
    monthly_schedules = set()
    for record_binding, source_binding in zip(records, sources, strict=True):
        month = int(record_binding["month"])
        record_path = context.path("platform", record_binding["record_path"])
        if not record_path.is_file():
            raise FileNotFoundError(f"MiLB monthly acquisition record is absent: {record_binding['record_path']}")
        context.add("platform", record_path, expected=record_binding["record_sha256"])
        record = _json(record_path)
        source_path = context.path("platform", source_binding["manifest_path"])
        verified = _verify_milb_collection_manifest(
            context, path=source_path, expected_sha256=source_binding["manifest_sha256"],
            season=season, month=month, identity=identity,
        )
        manifest = verified["manifest"]
        if (record.get("exit_code") != 0
                or record.get("requested_start") != f"{season}-{month:02d}-01"
                or record.get("requested_end") != f"{season}-{month:02d}-{monthrange(season, month)[1]:02d}"
                or record.get("snapshot_id") != manifest.get("snapshot_id")
                or record.get("manifest_sha256") != source_binding["manifest_sha256"]
                or record.get("manifest_path") not in (None, source_binding["manifest_path"])
                or record_binding.get("outcome") != record.get("outcome")
                or record_binding.get("source_complete") != record.get("source_complete")
                or record.get("source_complete") != (not verified["pending"])
                or record.get("lifecycle_pending", []) != verified["pending"]
                or record_binding.get("lifecycle_pending_count") != len(verified["pending"])
                or source_binding.get("lifecycle_pending") != verified["pending"]):
            raise TrainingReadinessAuditError("MiLB monthly record/wrapper differs from verified source collection")
        if manifest.get("snapshot_id") != annual["monthly_snapshot_ids"][month - 1]:
            raise TrainingReadinessAuditError("MiLB monthly snapshot ID differs from annual binding")
        if source_binding["manifest_sha256"] != annual["monthly_manifest_sha256s"][month - 1]:
            raise TrainingReadinessAuditError("MiLB monthly source hash differs from annual binding")
        monthly_schedules.update(verified["schedule_metadata"])
        for row in verified["pending"]:
            game_pk = int(row["game_pk"])
            key = (month, game_pk)
            if key in pending_by_observation:
                raise TrainingReadinessAuditError("MiLB pending observation repeats within a monthly inventory")
            pending_by_observation[key] = {**row, "month": month}

    mapping = annual.get("identity_mapping", {})
    mapping_path = context.path("repository", mapping.get("path", ""))
    if (not mapping_path.is_file() or context.add("repository", mapping_path,
                                                  expected=mapping.get("sha256")) is None):
        raise FileNotFoundError("MiLB annual identity mapping is absent")
    expected_mapping = "config/identity_mappings.t18.v1.json"
    if mapping.get("path") != expected_mapping:
        raise TrainingReadinessAuditError("MiLB annual assembly uses the wrong era identity mapping")
    producing = annual.get("producing_code", ())
    required_code = {"scripts/acquire_milb_training_history.py", "src/baseball_forecast/annual_rollup.py",
                     "src/milb_engine/ingest.py",
                     "src/milb_engine/statsapi_milb.py"}
    if not required_code <= {row.get("path") for row in producing}:
        raise TrainingReadinessAuditError("MiLB annual assembly omits producing-code bindings")
    for row in producing:
        path = context.path("repository", row["path"])
        if not path.is_file():
            raise FileNotFoundError(f"MiLB annual producing code is absent: {row['path']}")
        context.add("repository", path, expected=row["sha256"])

    full = annual.get("full_season_snapshot", {})
    full_record_path = context.path("platform", full.get("acquisition_record_path", ""))
    if not full_record_path.is_file():
        raise FileNotFoundError("MiLB full-season acquisition record is absent")
    context.add("platform", full_record_path, expected=full.get("acquisition_record_sha256"))
    full_record = _json(full_record_path)
    if (full_record.get("exit_code") != 0 or full_record.get("outcome") != "acquired"
            or full_record.get("source_complete") is not True
            or "--offline" not in full_record.get("command", ())
            or full_record.get("snapshot_id") != full.get("snapshot_id")
            or full_record.get("manifest_path") != full.get("manifest_path")
            or full_record.get("manifest_sha256") != full.get("manifest_sha256")):
        raise TrainingReadinessAuditError("MiLB full-season record differs from its accepted snapshot binding")
    full_path = context.path("platform", full.get("manifest_path", ""))
    verified_full = _verify_full_season_milb_snapshot(
        context, path=full_path, expected_sha256=full.get("manifest_sha256", ""),
        season=season, identity=identity,
    )
    if full.get("snapshot_id") != verified_full["manifest"].get("snapshot_id"):
        raise TrainingReadinessAuditError("MiLB full-season snapshot ID differs from its manifest")
    if annual.get("artifacts") != verified_full["manifest"].get("artifacts"):
        raise TrainingReadinessAuditError("MiLB annual artifact bindings differ from the replayed full-season snapshot")
    if not monthly_schedules <= verified_full["raw_metadata"]:
        raise TrainingReadinessAuditError("MiLB full-season snapshot omits monthly schedule lineage")

    _verify_milb_pending_resolutions(
        pending_by_observation, annual.get("pending_resolution", ()),
        full_game_ids=verified_full["game_ids"], full_raw_metadata=verified_full["raw_metadata"],
    )
    return {"monthly_snapshots": 12, "raw_team_observations": 0}


def _verify_snapshot(
    context: _Context, *, lane: str, season: int, month: int | None,
    snapshot_id: str, expected_sha256: str, identity: dict[str, Any] | None = None,
) -> dict[str, Any]:
    manifest_path = context.path("platform", Path(lane) / "snapshots" / snapshot_id / "manifest.json")
    if not manifest_path.is_file():
        raise FileNotFoundError(f"indexed monthly snapshot is absent: {manifest_path.relative_to(context.platform_root)}")
    context.add("platform", manifest_path, expected=expected_sha256)
    manifest = _json(manifest_path)
    if manifest.get("snapshot_id") != snapshot_id or manifest.get("provenance") != "real":
        raise TrainingReadinessAuditError("monthly source identity or provenance is contradictory")
    if not manifest.get("source_lineages"):
        raise TrainingReadinessAuditError("source manifest lacks transitive raw lineage")

    for artifact in manifest.get("artifacts", ()):
        path = _artifact_path(context, artifact["path"])
        if not path.is_file():
            raise FileNotFoundError(f"source artifact is absent: {artifact['path']}")
        context.add("platform", path, expected=artifact.get("sha256"))

    store = ImmutableRawStore(context.platform_root)
    schedules: list[tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]] = []
    lineage_by_metadata: dict[str, dict[str, Any]] = {}
    for lineage in manifest.get("source_lineages", ()):
        payload = _verify_raw_lineage(context, store, lineage)
        metadata_path = lineage.get("metadata_path")
        prior = lineage_by_metadata.get(metadata_path)
        if prior is not None and prior != lineage:
            raise TrainingReadinessAuditError("source manifest contains conflicting raw lineage metadata")
        lineage_by_metadata[metadata_path] = lineage
        if lineage.get("kind") == "schedule":
            document = json.loads(payload)
            schedules.append((lineage, _raw_game_rows(payload), document))
    if month is None:
        no_play_periods = manifest.get("no_play_periods", ())
        if not no_play_periods:
            raise TrainingReadinessAuditError("structural cancellation source lacks a no-play declaration")
        if identity is None:
            raise TrainingReadinessAuditError("structural cancellation lacks verified dated identity")
        if identity.get("organization_count") != 30:
            raise TrainingReadinessAuditError("structural cancellation lacks all dated MLB organizations")
        expected_levels = {row.canonical_level for row in identity["level_specs"]}
        admitted_levels = {str(row.get("level_id")) for row in identity.get("affiliations", ())
                           if row.get("level_id") not in (None, "MLB")}
        if not expected_levels <= admitted_levels:
            raise TrainingReadinessAuditError("structural cancellation lacks dated teams at every admitted level")
        for proof in no_play_periods:
            host = urlparse(str(proof.get("evidence_url", ""))).hostname
            try:
                evidence_date = date.fromisoformat(str(proof.get("evidence_date", "")))
            except ValueError as exc:
                raise TrainingReadinessAuditError("structural cancellation has invalid dated source proof") from exc
            if (proof.get("season") != season or proof.get("state") != "structurally_unavailable"
                    or evidence_date.year != season or host not in {"www.milb.com", "www.mlb.com"}):
                raise TrainingReadinessAuditError("structural cancellation has contradictory source proof")
        if {row.get("kind") for row in manifest.get("source_lineages", ())} != {"teams"}:
            raise TrainingReadinessAuditError("structural cancellation includes non-enumeration raw inputs")
        sports: set[int] = set()
        for lineage in manifest.get("source_lineages", ()):
            if lineage.get("kind") != "teams":
                continue
            scope = lineage.get("request_scope", {})
            sport_id = scope.get("sport_id")
            if scope.get("season") != season or sport_id not in identity["milb_sports"]:
                raise TrainingReadinessAuditError("structural source has the wrong team-enumeration scope")
            query = _statsapi_url(lineage, path="/api/v1/teams")
            _one_query(query, "season", str(season))
            _one_query(query, "sportId", str(sport_id))
            sports.add(sport_id)
        if sports != identity["milb_sports"]:
            raise TrainingReadinessAuditError("structural source omits a required MiLB sport enumeration")
        _replay_milb(
            context, manifest, {}, {}, lineage_by_metadata, identity=identity,
            season=season, expected_end=f"{season}-12-31",
        )
        return manifest
    if not schedules:
        raise TrainingReadinessAuditError("monthly source lacks an immutable raw schedule")

    expected_start = f"{season}-{month:02d}-01"
    expected_end = f"{season}-{month:02d}-{monthrange(season, month)[1]:02d}"
    manifest_scope = manifest.get("request_scope", {})
    season_end = f"{season}-12-31"
    if (manifest_scope.get("seasons") != [season]
            or manifest_scope.get("start_date") != expected_start
            or manifest_scope.get("end_date") != expected_end):
        raise TrainingReadinessAuditError("monthly source manifest is not an exact full calendar scope")
    if (manifest_scope.get("cutoff") != season_end
            or manifest_scope.get("outcome_cutoff", season_end) != season_end):
        raise TrainingReadinessAuditError("monthly source manifest lacks the fixed season-end outcome cutoff")
    if manifest_scope.get("game_pks") is not None:
        raise TrainingReadinessAuditError("monthly source manifest is game-filtered")
    if lane == "mlb":
        if (manifest_scope.get("team_ids") != [None]
                or manifest_scope.get("sport_ids") not in (None, [1])):
            raise TrainingReadinessAuditError("MLB monthly source manifest is not universal and unfiltered")
    elif (manifest_scope.get("team_ids") is not None or identity is None
          or set(manifest_scope.get("sport_ids") or ()) != identity["milb_sports"]
          or manifest_scope.get("include_rosters") is not True):
        raise TrainingReadinessAuditError("MiLB monthly source manifest is not universal and unfiltered")
    windows = manifest.get("schedule_windows", ())
    if not any(row.get("start_date") == expected_start and row.get("end_date") == expected_end for row in windows):
        raise TrainingReadinessAuditError("monthly source has the wrong schedule window")

    raw_hits: dict[str, list[tuple[dict[str, Any], dict[str, Any]]]] = {}
    raw_teams: set[str] = set()
    observed_sports: set[int] = set()
    for lineage, games, document in schedules:
        scope = lineage.get("request_scope", {})
        sport_id = _schedule_scope(lineage, lane=lane, start=expected_start, end=expected_end)
        observed_sports.add(sport_id)
        try:
            if lane == "mlb":
                validated = mlb_schedule_games(
                    json.dumps(document).encode(), expected_start=date.fromisoformat(expected_start),
                    expected_end=date.fromisoformat(expected_end), team_id=None,
                )
            else:
                validated = milb_schedule_games(
                    json.dumps(document).encode(), expected_start=date.fromisoformat(expected_start),
                    expected_end=date.fromisoformat(expected_end), sport_id=sport_id,
                )
        except TrainingReadinessAuditError:
            raise
        except Exception as exc:
            raise TrainingReadinessAuditError("raw schedule fails the accepted source parser") from exc
        if len(validated) != len(games):
            raise TrainingReadinessAuditError("accepted parser and decoded schedule counts differ")
        for game in validated:
            game_id = _raw_id(game)
            raw_hits.setdefault(game_id, []).append((dict(game), lineage))
            teams = game.get("teams", {})
            for side in ("home", "away"):
                team_id = teams.get(side, {}).get("team", {}).get("id")
                if team_id is not None:
                    raw_teams.add(str(team_id))

    cutoff_value = manifest_scope["cutoff"]
    try:
        outcome_cutoff = date.fromisoformat(cutoff_value)
    except (TypeError, ValueError) as exc:
        raise TrainingReadinessAuditError("source manifest lacks a valid outcome cutoff") from exc
    effective_games: dict[str, dict[str, Any]] = {}
    cutoff_exclusions: set[str] = set()
    for game_id, hits in raw_hits.items():
        eligible = [row for row, _ in hits if _schedule_cutoff_reason(row, outcome_cutoff) is None]
        if eligible:
            effective_games[game_id] = max(eligible, key=_schedule_rank)
        else:
            cutoff_exclusions.add(game_id)
    lane_counts = manifest.get("counts", {}) if isinstance(manifest.get("counts"), dict) else {}
    declared_scheduled = manifest.get("scheduled_game_count", lane_counts.get("game"))
    if declared_scheduled != len(effective_games):
        raise TrainingReadinessAuditError("scheduled-game count differs from the decoded raw schedule")
    canonical = _read_table(context, manifest, "game")
    canonical_ids = [str(row.get("source_game_id", row.get("game_id", ""))).rsplit(":", 1)[-1] for row in canonical]
    if len(canonical_ids) != len(set(canonical_ids)):
        raise TrainingReadinessAuditError("canonical snapshot contains duplicate game IDs")
    declared_normalized = manifest.get("normalized_game_count", lane_counts.get("game"))
    if declared_normalized != len(canonical_ids):
        raise TrainingReadinessAuditError("normalized-game count differs from canonical rows")
    for row in canonical:
        raw_members = row.get("raw_artifacts")
        if isinstance(raw_members, list):
            if not raw_members:
                raise TrainingReadinessAuditError("canonical game has empty raw-artifact lineage")
            for member in raw_members:
                source = lineage_by_metadata.get(member.get("metadata_path")) if isinstance(member, dict) else None
                if source is None or any(member.get(field) != source.get(field) for field in
                                         ("metadata_path", "payload_path", "payload_sha256", "source_id",
                                          "source_revision", "retrieved_at", "request_url")):
                    raise TrainingReadinessAuditError("canonical game raw metadata differs from verified source lineage")
        else:
            member = row.get("raw_artifact")
            source = lineage_by_metadata.get(member)
            if not isinstance(member, str) or source is None:
                raise TrainingReadinessAuditError("canonical game lacks verified raw metadata lineage")
            game_pk = source.get("request_scope", {}).get("game_pk")
            if game_pk is not None and str(game_pk) != str(row.get("source_game_id")):
                raise TrainingReadinessAuditError("canonical game raw request is for a different game")

    incomplete: set[str] = set()
    for name in ("incomplete_games", "incomplete"):
        artifact = next((row for row in manifest.get("artifacts", ()) if str(row.get("path", "")).endswith(f"{name}.json")), None)
        if artifact:
            incomplete |= _declared_game_ids(_json(_artifact_path(context, artifact["path"])))
    if manifest.get("schedule_exclusions") or manifest.get("excluded_game_ids"):
        raise TrainingReadinessAuditError("source-declared exclusions cannot replace raw schedule reconciliation")
    expected_exclusions: set[str] = set()
    for game_id, game in effective_games.items():
        status = game.get("status", {})
        state = str(status.get("abstractGameState", "")).lower()
        code = str(status.get("statusCode", status.get("codedGameState", ""))).upper()
        is_regular = game.get("gameType", "R") == "R"
        is_terminal = state == "final" or code in {"F", "O"}
        if not (is_regular and is_terminal):
            expected_exclusions.add(game_id)
    omitted = set(effective_games) - set(canonical_ids) - incomplete
    if omitted:
        raise TrainingReadinessAuditError("terminal regular-season schedule game omitted from canonical snapshot: " + ",".join(sorted(omitted)))
    unknown_canonical = set(canonical_ids) - set(effective_games)
    if unknown_canonical:
        raise TrainingReadinessAuditError("canonical game is outside the decoded raw schedule scope")
    if incomplete and manifest.get("incomplete_count", manifest.get("incomplete_game_count")) != len(incomplete):
        raise TrainingReadinessAuditError("incomplete-game count differs from its explicit inventory")
    if incomplete:
        raise TrainingReadinessAuditError("training-readiness source contains incomplete scheduled games")
    if not raw_hits:
        if any(document.get("dates") or document.get("totalGames", 0) for _, _, document in schedules) or canonical_ids:
            raise TrainingReadinessAuditError("claimed empty month is not proved by its raw schedule")
    if lane == "mlb":
        replayed = _replay_mlb(context, manifest, raw_hits, effective_games, lineage_by_metadata)
        if len(replayed["game"]) != len(canonical_ids):
            raise TrainingReadinessAuditError("MLB replayed game denominator differs")
    else:
        if identity is None:
            raise TrainingReadinessAuditError("MiLB normalization replay lacks verified dated identity")
        _replay_milb(context, manifest, raw_hits, effective_games, lineage_by_metadata,
                     identity=identity, season=season, expected_end=expected_end)
    return {**manifest, "_audit_raw_team_ids": sorted(raw_teams),
            "_audit_expected_exclusions": sorted(expected_exclusions | cutoff_exclusions),
            "_audit_observed_sports": sorted(observed_sports)}


def _verify_annual_sources(context: _Context, annual_paths: tuple[Path, ...]) -> dict[str, int]:
    snapshots = 0
    raw_teams = 0
    for annual_path in annual_paths:
        annual = _json(annual_path)
        for artifact in annual.get("artifacts", ()):
            artifact_path = context.path("platform", artifact["path"])
            if not artifact_path.is_file():
                raise FileNotFoundError(f"annual canonical artifact is absent: {artifact['path']}")
            context.add("platform", artifact_path, expected=artifact["sha256"])
        lane = {"mlb": "mlb", "milb": "milb", "mlb_aggregates_events": "mlb", "milb_aggregates": "milb"}.get(annual.get("lane"))
        if lane is None:
            raise TrainingReadinessAuditError("annual manifest has an unknown lane")
        season = annual.get("season")
        if isinstance(season, bool) or not isinstance(season, int):
            raise TrainingReadinessAuditError("annual manifest has an invalid season")
        if (annual.get("provenance") != "real" or annual.get("gaps", [])
                or annual.get("state") not in {"observed", "structurally_unavailable"}):
            raise TrainingReadinessAuditError("annual manifest is not a complete real-source state")
        ids = annual.get("monthly_snapshot_ids", [])
        digests = annual.get("monthly_manifest_sha256s", [])
        if len(ids) != len(digests):
            raise TrainingReadinessAuditError("annual source IDs and hashes have different lengths")
        if annual.get("state") != "structurally_unavailable":
            if (list(annual.get("observed_months", [])) != list(range(1, 13)) or len(ids) != 12
                    or len(set(ids)) != 12 or len(set(digests)) != 12):
                raise TrainingReadinessAuditError("annual manifest is missing a calendar month")
        identities = annual.get("identity_manifests", ())
        if len(identities) != 1:
            raise TrainingReadinessAuditError("annual manifest lacks one dated identity binding")
        identity_path = context.path("platform", identities[0]["manifest_path"])
        if not identity_path.is_file():
            raise FileNotFoundError("dated identity manifest is absent")
        identity = _verify_identity(
            context, identity_path, expected_sha256=identities[0]["sha256"], season=season,
        )
        if identity["organization_count"] != annual.get("organization_count"):
            raise TrainingReadinessAuditError("annual organization denominator differs from raw identity enumeration")
        if annual.get("state") == "structurally_unavailable":
            if lane != "milb" or season != 2020 or len(ids) != 1:
                raise TrainingReadinessAuditError("only the proved 2020 MiLB cancellation may be structural")
            source = _verify_snapshot(context, lane=lane, season=season, month=None,
                                      snapshot_id=ids[0], expected_sha256=digests[0], identity=identity)
            evidence = [row for row in source.get("no_play_periods", ()) if row.get("season") == 2020]
            if not evidence or any(not row.get("evidence_url") or not row.get("evidence_date") for row in evidence):
                raise TrainingReadinessAuditError("2020 MiLB cancellation lacks dated source evidence")
            snapshots += 1
            continue
        assembled_milb = lane == "milb" and annual.get("assembly_method") == "milb_full_season_replay_v1"
        if assembled_milb:
            assembly = _verify_milb_annual_assembly(context, annual, season=season, identity=identity)
            snapshots += assembly["monthly_snapshots"]
            raw_teams += assembly["raw_team_observations"]
        else:
            for month, (snapshot_id, digest) in enumerate(zip(ids, digests, strict=True), 1):
                source = _verify_snapshot(context, lane=lane, season=season, month=month,
                                          snapshot_id=snapshot_id, expected_sha256=digest,
                                          identity=identity if lane == "milb" else None)
                snapshots += 1
                raw_teams += len(source.get("_audit_raw_team_ids", ()))

        active = identity["affiliations"]
        if lane == "milb":
            admitted_teams = {str(row["team_id"]) for row in active
                              if row.get("team_id") and row.get("level_id") != "MLB"}
            team_artifact = next((row for row in annual.get("artifacts", ()) if row.get("table") == "team"), None)
            if team_artifact is None:
                raise TrainingReadinessAuditError("MiLB annual manifest lacks its admitted-team artifact")
            team_path = context.path("platform", team_artifact["path"])
            if not team_path.is_file():
                raise FileNotFoundError("MiLB annual admitted-team artifact is absent")
            context.add("platform", team_path, expected=team_artifact["sha256"])
            team_rows = pq.read_table(team_path).to_pylist()
            if len(team_rows) != team_artifact.get("row_count"):
                raise TrainingReadinessAuditError("MiLB annual admitted-team count differs")
            team_index = {str(row["team_id"]): row for row in team_rows if row.get("team_id")}
            admitted_levels = {
                canonical_level_with_affiliation(
                    team_index[str(row["team_id"])], season=season,
                    affiliation_level=str(row["level_id"]),
                )
                for row in active
                if row.get("team_id") and row.get("level_id") not in (None, "MLB")
                and str(row["team_id"]) in team_index
            }
            if not admitted_levels:
                raise TrainingReadinessAuditError("MiLB annual identity has no admitted affiliated levels")
            observed_teams = {str(row["team_id"]) for row in team_rows if row.get("team_id")}
            if assembled_milb and set(annual.get("observed_levels", ())) != admitted_levels:
                raise TrainingReadinessAuditError("MiLB annual observed-level binding differs from dated admitted affiliations")
            if not assembled_milb and {
                    str(row.get("canonical_level", row.get("level_id")))
                    for row in team_rows if row.get("canonical_level", row.get("level_id"))
            } != admitted_levels:
                raise TrainingReadinessAuditError("MiLB level denominator differs from dated admitted affiliations")
            if observed_teams != admitted_teams:
                raise TrainingReadinessAuditError("MiLB team denominator differs from dated admitted affiliations")
        if not assembled_milb:
            _replay_annual(
                context, annual, lane=lane, season=season, snapshot_ids=list(ids), identity=identity,
            )
    return {"monthly_snapshots": snapshots, "raw_team_observations": raw_teams}


def _member_rows(context: _Context, scope: str) -> list[dict[str, str]]:
    return [context.members[scope][path] for path in sorted(context.members[scope])]


def _verify_cohort_contract_bindings(
    ready: dict[str, Any], cohort: CohortReadinessManifest,
    contracts: dict[tuple[str, str], DatasetContractManifest],
) -> None:
    for spec_id, row in ready.items():
        final = next((value for (sid, fid), value in contracts.items()
                      if sid == spec_id and fid.endswith("-final")), None)
        if final is None:
            raise TrainingReadinessAuditError(f"ready spec lacks an indexed final contract: {spec_id}")
        if (cohort.observed_row_counts.get(spec_id) != row.observed_row_count
                or cohort.training_rows_sha256.get(spec_id) != final.train_rows_sha256
                or cohort.evaluation_rows_sha256.get(spec_id) != final.evaluation_rows_sha256
                or cohort.training_follow_up_sha256.get(spec_id) != final.training_follow_up_sha256):
            raise TrainingReadinessAuditError("cohort manifest contains fabricated count or row hashes")


def _verify_spec_states(prereg: Preregistration, rows: tuple[Any, ...]) -> tuple[dict[str, set[str]], dict[str, str]]:
    owner_by_spec = {spec.spec_id: {req.owner_task for req in spec.prerequisites} for spec in prereg.specs}
    family_by_spec = {spec.spec_id: spec.target_family.value for spec in prereg.specs}
    for row in rows:
        if owner_by_spec[row.spec_id] != {"T18"} and row.state != "deferred_other_task":
            raise TrainingReadinessAuditError("downstream-owned frozen spec is not deferred")
        if owner_by_spec[row.spec_id] == {"T18"} and family_by_spec[row.spec_id] in {"count", "rate"}:
            if row.state != "ready":
                raise TrainingReadinessAuditError(
                    f"mandatory annual baseline spec is not ready: {row.spec_id}"
                )
        elif owner_by_spec[row.spec_id] == {"T18"}:
            if row.state not in {"ready", "unsupported"}:
                raise TrainingReadinessAuditError(
                    f"T18 long-horizon spec lacks a final ready/unsupported decision: {row.spec_id}"
                )
            if row.state == "unsupported" and (row.observed_row_count != 0 or not row.gaps):
                raise TrainingReadinessAuditError(
                    f"unsupported T18 spec lacks evidence-backed gaps: {row.spec_id}"
                )
    return owner_by_spec, family_by_spec


def _report(
    *, verdict: str, index_path: str, index_sha256: str | None, context: _Context,
    issues: list[str], summary: dict[str, Any] | None = None,
) -> dict[str, Any]:
    command = "offline-training-readiness-audit"
    return {
        "schema_version": "1.0.0",
        "audit_id": "t18-training-readiness-v1",
        "gate": "training-readiness",
        "provenance": "real" if verdict == "pass" else "unverified",
        "verdict": verdict,
        "input_index": {"path": index_path, "sha256": index_sha256},
        "summary": summary or {"readiness_state": "not-audited"},
        "checks": context.checks,
        "issues": issues,
        "platform_members": _member_rows(context, "platform"),
        "repository_members": _member_rows(context, "repository"),
        "executions": [{"command": command, "exit_code": 0 if verdict == "pass" else 1,
                        "tests": ["immutable input index", "raw-to-canonical semantic replay"]}],
        "limitations": [
            "Synthetic fixtures exercise audit mechanics but cannot establish real-source authenticity.",
            "A passing readiness audit establishes input integrity and support, not forecast quality.",
            "Optional tracking and pregame cohorts remain owned by their later frozen tasks.",
        ],
    }


def audit_training_readiness(
    platform_root: Path, input_index: Path, *, repository_root: Path = REPOSITORY_ROOT,
) -> dict[str, Any]:
    """Audit an explicit immutable T18 input index without writes, fetches, or training."""
    context = _Context(platform_root, repository_root)
    index_path = input_index if input_index.is_absolute() else context.path("platform", input_index)
    try:
        relative_index = str(index_path.resolve(strict=False).relative_to(context.platform_root))
    except ValueError:
        return _report(verdict="fail", index_path=str(input_index), index_sha256=None,
                       context=context, issues=["input index escapes the explicit platform root"])
    if not index_path.is_file():
        return _report(verdict="insufficient-evidence", index_path=relative_index,
                       index_sha256=None, context=context,
                       issues=["actual immutable training-readiness input index is absent"])
    try:
        index_sha = context.add("platform", index_path)
        index = TrainingReadinessInputIndex.model_validate(_json(index_path))
        refs = [
            index.preregistration, index.frozen_t17_handoff, index.source_registry,
            index.acquisition_config, index.historical_identity_config,
            index.readiness_manifest, index.cohort_manifest, index.readiness_evidence,
            *index.annual_manifests, *index.feature_manifests, *index.label_manifests,
            *index.contract_manifests, *index.producing_code, *index.validating_code,
            *index.transform_proofs,
        ]
        paths = {(ref.scope, ref.path): context.indexed(ref) for ref in refs}
        context.check("indexed-inputs", count=len(paths))

        prereg_path = paths[(index.preregistration.scope, index.preregistration.path)]
        prereg = Preregistration.model_validate_json(prereg_path.read_text(encoding="utf-8"))
        prereg_sha = preregistration_sha256(prereg)
        t17_path = paths[(index.frozen_t17_handoff.scope, index.frozen_t17_handoff.path)]
        t17 = _json(t17_path)
        if t17.get("task") != "T17" or t17.get("preregistration_sha256") != prereg_sha:
            raise TrainingReadinessAuditError("frozen T17 handoff differs from the canonical preregistration")
        owned_prereg = next((row for row in t17.get("owned_files", ())
                             if row.get("path") == index.preregistration.path), None)
        if owned_prereg is None or owned_prereg.get("sha256") != index.preregistration.sha256:
            raise TrainingReadinessAuditError("frozen T17 handoff does not bind the preregistration bytes")
        for member in t17.get("owned_files", ()):
            member_path = context.path("repository", member["path"])
            if not member_path.is_file():
                raise FileNotFoundError(f"frozen T17 member is absent: {member['path']}")
            context.add("repository", member_path, expected=member["sha256"])
        context.check("frozen-t17-handoff", members=len(t17.get("owned_files", ())))

        registry_path = paths[(index.source_registry.scope, index.source_registry.path)]
        validate_registry(registry_path)
        acquisition_path = paths[(index.acquisition_config.scope, index.acquisition_config.path)]
        acquisition = validate_acquisition_config(context.repository_root, acquisition_path)
        if (acquisition.get("base_registry") != index.source_registry.path
                or acquisition.get("base_registry_sha256") != index.source_registry.sha256
                or acquisition.get("historical_identity_config") != index.historical_identity_config.path
                or acquisition.get("historical_identity_config_sha256") != index.historical_identity_config.sha256):
            raise TrainingReadinessAuditError("T18 acquisition plan differs from its indexed registry or identity config")
        context.check("t18-acquisition-config", first_season=acquisition["requested_window"]["first_season"],
                      last_season=acquisition["requested_window"]["last_season"])
        t17_sha = index.frozen_t17_handoff.sha256
        source_sha = index.acquisition_config.sha256
        annual_paths = tuple(paths[(ref.scope, ref.path)] for ref in index.annual_manifests)
        feature_paths = tuple(paths[(ref.scope, ref.path)] for ref in index.feature_manifests)
        label_paths = tuple(paths[(ref.scope, ref.path)] for ref in index.label_manifests)
        contract_paths = tuple(paths[(ref.scope, ref.path)] for ref in index.contract_manifests)

        rich_path = paths[(index.readiness_manifest.scope, index.readiness_manifest.path)]
        rich = TrainingReadinessManifest.model_validate_json(rich_path.read_text(encoding="utf-8"))
        if rich.preregistration_sha256 != prereg_sha or rich.frozen_t17_handoff_sha256 != t17_sha or rich.source_config_sha256 != source_sha:
            raise TrainingReadinessAuditError("published readiness does not bind the frozen T17/config inputs")
        rebuilt = build_verified_readiness(
            preregistration=prereg, annual_manifests=annual_paths,
            feature_manifests=feature_paths, label_manifests=label_paths,
            contract_manifests=contract_paths, generated_at=rich.generated_at,
            t17_handoff_sha256=t17_sha, source_config_sha256=source_sha,
        )
        if rebuilt != rich.model_copy(update={"compatible_payload_sha256": None}):
            raise TrainingReadinessAuditError("published rich readiness differs from independent semantic replay")
        context.check("rich-readiness-replay", specs=len(rebuilt.specs))

        frozen_ids = [spec.spec_id for spec in prereg.specs]
        if [row.spec_id for row in rebuilt.specs] != frozen_ids:
            raise TrainingReadinessAuditError("readiness does not account for every frozen spec in order")
        owner_by_spec, family_by_spec = _verify_spec_states(prereg, rebuilt.specs)
        ready = {row.spec_id: row for row in rebuilt.specs if row.state == "ready"}
        if not ready:
            raise TrainingReadinessAuditError("published readiness has no genuinely ready annual cohort")

        cohort_path = paths[(index.cohort_manifest.scope, index.cohort_manifest.path)]
        cohort = CohortReadinessManifest.model_validate_json(cohort_path.read_text(encoding="utf-8"))
        compatible_path = paths[(index.readiness_evidence.scope, index.readiness_evidence.path)]
        compatible = ReadinessEvidence.model_validate_json(compatible_path.read_text(encoding="utf-8"))
        if compatible.manifest_sha256 != context.digests.file(cohort_path):
            raise TrainingReadinessAuditError("T17-compatible evidence does not bind the cohort manifest")
        if (compatible.preregistration_sha256 != prereg_sha
                or set(compatible.ready_spec_ids) != set(ready)
                or compatible.observed_row_counts != {key: row.observed_row_count for key, row in ready.items()}
                or rich.compatible_payload_sha256 != context.digests.file(compatible_path)):
            raise TrainingReadinessAuditError("T17-compatible readiness fields differ from rebuilt readiness")

        contracts: dict[tuple[str, str], DatasetContractManifest] = {}
        chronology_contracts = 0
        for path in contract_paths:
            contract = DatasetContractManifest.model_validate_json(path.read_text(encoding="utf-8"))
            loaded = load_dataset_contract(context.platform_root, path.relative_to(context.platform_root), preregistration=prereg)
            if not loaded["evaluation_rows"]:
                raise TrainingReadinessAuditError("dataset contract reload produced an empty evaluation partition")
            for path_field, digest_field in (
                ("feature_manifest_path", "feature_manifest_sha256"),
                ("label_manifest_path", "label_manifest_sha256"),
                ("train_rows_path", "train_rows_sha256"),
                ("evaluation_rows_path", "evaluation_rows_sha256"),
                ("training_follow_up_path", "training_follow_up_sha256"),
                ("population_evidence_path", "population_evidence_sha256"),
                ("cohort_inputs_path", "cohort_inputs_sha256"),
                ("preprocessor_path", "preprocessor_sha256"),
            ):
                member_path = context.path("platform", getattr(contract, path_field))
                context.add("platform", member_path, expected=getattr(contract, digest_field))
            for manifest_field in ("feature_manifest_path", "label_manifest_path"):
                dataset_manifest = _json(context.path("platform", getattr(contract, manifest_field)))
                data_path = context.path("platform", dataset_manifest["data_path"])
                context.add("platform", data_path, expected=dataset_manifest["data_sha256"])
            for source_path, source_hash in contract.source_manifests.items():
                source = Path(source_path)
                source = source if source.is_absolute() else context.path("platform", source)
                context.add("platform", source, expected=source_hash)
            for identity_path_value, identity_hash in contract.identity_manifests.items():
                identity_source = Path(identity_path_value)
                identity_source = identity_source if identity_source.is_absolute() else context.path("platform", identity_source)
                context.add("platform", identity_source, expected=identity_hash)
            if contract.chronology_binding is not None:
                chronology_contracts += 1
                chronology_code = next((ref for ref in index.producing_code
                                        if ref.path == "src/baseball_forecast/chronology.py"), None)
                normalizer_code = next((ref for ref in index.producing_code
                                        if ref.path == "src/milb_engine/statsapi_milb.py"), None)
                compatibility_code = next((ref for ref in index.producing_code
                                            if ref.path == (
                                                "src/baseball_core/"
                                                "milb_replay_compatibility.py"
                                            )), None)
                if (chronology_code is None
                        or chronology_code.sha256 != contract.chronology_binding.resolver_sha256):
                    raise TrainingReadinessAuditError(
                        "chronology dataset contract lacks its exact producing-code binding")
                if (normalizer_code is None
                        or normalizer_code.sha256
                        != contract.chronology_binding.normalizer_sha256
                        or compatibility_code is None
                        or compatibility_code.sha256
                        != contract.chronology_binding.replay_compatibility_sha256):
                    raise TrainingReadinessAuditError(
                        "chronology dataset contract lacks its exact replay-code bindings"
                    )
                if not set(
                    contract.chronology_binding.legacy_compatibility_manifest_sha256s
                ) <= set(contract.source_manifests.values()):
                    raise TrainingReadinessAuditError(
                        "chronology compatibility manifests are absent from canonical sources"
                    )
                store = ImmutableRawStore(context.platform_root)
                completion_hashes: set[str] = set()
                for index_path_value, index_hash in contract.chronology_binding.source_indexes.items():
                    source_index_path = Path(index_path_value).resolve()
                    try:
                        source_index_path.relative_to(context.platform_root)
                    except ValueError as exc:
                        raise TrainingReadinessAuditError(
                            "chronology source index escapes the platform root") from exc
                    context.add("platform", source_index_path, expected=index_hash)
                    chronology_source = _json(source_index_path)
                    for source in chronology_source.get("sources", ()):
                        artifact = source.get("artifact", {})
                        _verify_raw_lineage(context, store, artifact)
                        completion_hashes.add(str(artifact.get("payload_sha256")))
                if completion_hashes != set(contract.chronology_binding.completion_payload_sha256s):
                    raise TrainingReadinessAuditError(
                        "chronology completion-source hashes differ from the dataset contract")
            contracts[(contract.spec_id, contract.fold_id)] = contract
        _verify_cohort_contract_bindings(ready, cohort, contracts)
        source_digest = hashlib.sha256("\n".join(sorted(
            row.source_snapshot_sha256 for row in rebuilt.annual_coverage
        )).encode()).hexdigest()
        if cohort.source_snapshot_sha256 != {spec_id: source_digest for spec_id in ready}:
            raise TrainingReadinessAuditError("cohort manifest source hash differs from verified annual coverage")
        context.check("t17-cohort-bindings", ready_specs=len(ready), contracts=len(contracts))
        context.check("milb-feature-chronology", contracts=chronology_contracts)

        source_summary = _verify_annual_sources(context, annual_paths)
        context.check("raw-canonical-reconciliation", **source_summary)

        for proof_ref in index.transform_proofs:
            proof = _json(paths[(proof_ref.scope, proof_ref.path)])
            bound_sources = set(proof.get("source_manifest_sha256s", ()))
            indexed_sources = {ref.sha256 for ref in index.annual_manifests}
            for annual_path in annual_paths:
                indexed_sources.update(_json(annual_path).get("monthly_manifest_sha256s", ()))
            code = proof.get("code", ())
            bound_code = {(row.get("path"), row.get("sha256")) for row in code if isinstance(row, dict)}
            indexed_code = {(ref.path, ref.sha256) for ref in index.producing_code}
            if not bound_sources <= indexed_sources or not bound_code <= indexed_code:
                raise TrainingReadinessAuditError("accepted transform proof is stale or binds unindexed inputs")
        normalizer_ref = next(
            ref for ref in index.producing_code
            if ref.path == "src/milb_engine/statsapi_milb.py"
        )
        compatibility_ref = next(
            ref for ref in index.producing_code
            if ref.path == "src/baseball_core/milb_replay_compatibility.py"
        )
        if (normalizer_ref.sha256 != milb_normalizer_sha256()
                or compatibility_ref.sha256 != replay_compatibility_sha256()):
            raise TrainingReadinessAuditError(
                "running MiLB replay code differs from the indexed implementation"
            )
        context.check(
            "raw-source-normalization-replay",
            proofs=len(index.transform_proofs),
            implementation="pinned production normalizers plus dataset-contract reload",
            milb_normalizer_sha256=normalizer_ref.sha256,
            milb_replay_compatibility_sha256=compatibility_ref.sha256,
        )

        summary = {
            "readiness_state": "ready-for-mandatory-annual-baselines",
            "frozen_spec_count": len(frozen_ids),
            "ready_spec_count": len(ready),
            "ready_mandatory_annual_spec_count": sum(
                row.state == "ready" and family_by_spec[row.spec_id] in {"count", "rate"}
                for row in rebuilt.specs if owner_by_spec[row.spec_id] == {"T18"}
            ),
            "deferred_tasks": ["T28", "T29", "T34"],
            "annual_manifest_count": len(annual_paths),
            "contract_manifest_count": len(contract_paths),
            **source_summary,
        }
        return _report(verdict="pass", index_path=relative_index, index_sha256=index_sha,
                       context=context, issues=[], summary=summary)
    except FileNotFoundError as exc:
        return _report(verdict="insufficient-evidence", index_path=relative_index,
                       index_sha256=context.digests.file(index_path), context=context,
                       issues=[str(exc)])
    except (TrainingReadinessAuditError, ValidationError, ValueError, KeyError, TypeError, OSError) as exc:
        return _report(verdict="fail", index_path=relative_index,
                       index_sha256=context.digests.file(index_path), context=context,
                       issues=[str(exc)])


def write_training_readiness_report(
    report: dict[str, Any], *, json_path: Path, markdown_path: Path | None = None,
) -> None:
    """Write only the audit result; this never writes or repairs readiness evidence."""
    json_path.parent.mkdir(parents=True, exist_ok=True)
    payload = (json.dumps(report, sort_keys=True, separators=(",", ":")) + "\n").encode()
    json_path.write_bytes(payload)
    if markdown_path is not None:
        markdown_path.parent.mkdir(parents=True, exist_ok=True)
        issues = "\n".join(f"- {item}" for item in report["issues"]) or "- None"
        markdown_path.write_text(
            "# T18 training-readiness audit\n\n"
            f"Verdict: **{report['verdict']}**\n\n"
            f"Readiness state: `{report['summary']['readiness_state']}`\n\n"
            "## Issues\n\n" + issues + "\n",
            encoding="utf-8",
        )


__all__ = [
    "InputReference", "TrainingReadinessAuditError", "TrainingReadinessInputIndex",
    "audit_training_readiness", "write_training_readiness_report",
]
