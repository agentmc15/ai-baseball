"""Raw-backed MiLB completion chronology for final game-derived facts.

Official dates remain canonical.  This module only decides when a final box can
be used by a historical feature cutoff; it never rewrites the game's date.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import date, datetime, time, timezone
import hashlib
import json
from pathlib import Path
from typing import Any, Literal, Mapping
from urllib.parse import urlparse

import pyarrow.parquet as pq
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from baseball_core.contracts import require_utc
from baseball_core.milb_replay_compatibility import (
    milb_normalizer_sha256,
    project_legacy_ordinary_final_game_rows,
    replay_compatibility_sha256,
)
from baseball_core.storage import ImmutableRawStore, RawArtifact
from milb_engine.statsapi_milb import normalize_game


CHRONOLOGY_SCHEMA_VERSION = "milb_feature_chronology_v1"
SOURCE_INDEX_SCHEMA_VERSION = "milb_feature_chronology_sources_v1"
_DIGEST = r"^[0-9a-f]{64}$"
_TERMINAL = {"final", "completed early", "game over"}


def _canonical_bytes(value: object) -> bytes:
    return (json.dumps(value, sort_keys=True, separators=(",", ":"),
                       ensure_ascii=False, allow_nan=False) + "\n").encode()


def resolver_sha256() -> str:
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def _when(value: object, label: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{label} is not an ISO timestamp") from exc
    return require_utc(parsed, label)


def _official_end(value: date) -> datetime:
    return datetime.combine(value, time(23, 59, 59), tzinfo=timezone.utc)


class GameCompletionBoundary(BaseModel):
    """The source-supported boundary for all final facts from one MiLB game."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    source_game_id: str
    game_id: str
    official_date: date
    resolution: Literal[
        "actual_completion_instant",
        "source_supported_conservative_boundary",
        "source_completion_date_convention",
        "unresolved_completion_interval",
    ]
    eligibility_at: datetime
    lower_bound: datetime
    upper_bound: datetime
    terminal_play_end_at: datetime | None = None
    has_nonmonotone_play_end_times: bool = False
    schedule_row_sha256s: tuple[str, ...]
    source_payload_sha256s: tuple[str, ...]

    @field_validator("eligibility_at", "lower_bound", "upper_bound", "terminal_play_end_at")
    @classmethod
    def utc(cls, value: datetime | None) -> datetime | None:
        return require_utc(value) if value is not None else None

    @model_validator(mode="after")
    def ordered(self) -> "GameCompletionBoundary":
        if self.lower_bound > self.upper_bound:
            raise ValueError("completion interval is reversed")
        if not self.schedule_row_sha256s or not self.source_payload_sha256s:
            raise ValueError("completion boundary lacks raw source hashes")
        if self.resolution == "unresolved_completion_interval":
            if self.eligibility_at != self.upper_bound or self.lower_bound == self.upper_bound:
                raise ValueError("unresolved completion must retain a nonempty interval")
        elif self.resolution in {
            "actual_completion_instant", "source_supported_conservative_boundary"
        } and not (self.lower_bound == self.upper_bound == self.eligibility_at):
            raise ValueError("resolved completion boundary must be exact")
        elif (self.resolution == "source_completion_date_convention"
              and not self.lower_bound <= self.eligibility_at <= self.upper_bound):
            raise ValueError("completion date convention lies outside its source interval")
        if self.resolution == "actual_completion_instant":
            if (self.terminal_play_end_at != self.eligibility_at
                    or self.has_nonmonotone_play_end_times):
                raise ValueError("actual completion requires a clean terminal-play clock")
        elif self.resolution == "source_supported_conservative_boundary":
            if (self.terminal_play_end_at is None
                    or not (self.has_nonmonotone_play_end_times
                            or self.terminal_play_end_at != self.eligibility_at)):
                raise ValueError("conservative completion requires explicit clock anomaly evidence")
        elif self.terminal_play_end_at is not None or self.has_nonmonotone_play_end_times:
            raise ValueError("non-play completion cannot contain terminal-play clock evidence")
        return self


class ChronologyContractBinding(BaseModel):
    """Compact replay binding persisted in a dataset contract."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: Literal["milb_feature_chronology_v1"] = CHRONOLOGY_SCHEMA_VERSION
    resolver_sha256: str = Field(pattern=_DIGEST)
    normalizer_sha256: str = Field(pattern=_DIGEST)
    replay_compatibility_sha256: str = Field(pattern=_DIGEST)
    result_sha256: str = Field(pattern=_DIGEST)
    source_indexes: dict[str, str]
    schedule_payload_sha256s: tuple[str, ...]
    completion_payload_sha256s: tuple[str, ...]
    legacy_compatibility_manifest_sha256s: tuple[str, ...]

    @model_validator(mode="after")
    def complete(self) -> "ChronologyContractBinding":
        values = (
            self.resolver_sha256,
            self.normalizer_sha256,
            self.replay_compatibility_sha256,
            self.result_sha256,
            *self.source_indexes.values(),
            *self.schedule_payload_sha256s,
            *self.completion_payload_sha256s,
            *self.legacy_compatibility_manifest_sha256s,
        )
        if (not self.schedule_payload_sha256s
                or any(len(value) != 64 or any(c not in "0123456789abcdef" for c in value)
                       for value in values)):
            raise ValueError("chronology binding has invalid source hashes")
        return self


class MiLBFeatureChronology(BaseModel):
    """Resolved chronology shared by features, population facts and replay."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: Literal["milb_feature_chronology_v1"] = CHRONOLOGY_SCHEMA_VERSION
    resolver_sha256: str = Field(pattern=_DIGEST)
    normalizer_sha256: str = Field(pattern=_DIGEST)
    replay_compatibility_sha256: str = Field(pattern=_DIGEST)
    source_indexes: dict[str, str]
    schedule_payload_sha256s: tuple[str, ...]
    completion_payload_sha256s: tuple[str, ...]
    legacy_compatibility_manifest_sha256s: tuple[str, ...]
    games: tuple[GameCompletionBoundary, ...]

    @model_validator(mode="after")
    def unique(self) -> "MiLBFeatureChronology":
        identifiers = [row.game_id for row in self.games]
        source_ids = [row.source_game_id for row in self.games]
        if len(identifiers) != len(set(identifiers)) or len(source_ids) != len(set(source_ids)):
            raise ValueError("chronology has conflicting game identity")
        return self

    @property
    def result_sha256(self) -> str:
        return hashlib.sha256(_canonical_bytes(self.model_dump(mode="json"))).hexdigest()

    @property
    def binding(self) -> ChronologyContractBinding:
        return ChronologyContractBinding(
            resolver_sha256=self.resolver_sha256,
            normalizer_sha256=self.normalizer_sha256,
            replay_compatibility_sha256=self.replay_compatibility_sha256,
            result_sha256=self.result_sha256,
            source_indexes=self.source_indexes,
            schedule_payload_sha256s=self.schedule_payload_sha256s,
            completion_payload_sha256s=self.completion_payload_sha256s,
            legacy_compatibility_manifest_sha256s=(
                self.legacy_compatibility_manifest_sha256s
            ),
        )

    def for_game(self, game_id: object) -> GameCompletionBoundary:
        value = str(game_id)
        row = next((item for item in self.games if item.game_id == value), None)
        if row is None:
            raise ValueError(f"MiLB game lacks bound chronology: {value}")
        return row

    def require_supported_cutoff(self, cutoff: datetime, *, lookback_start: datetime) -> None:
        cutoff = require_utc(cutoff)
        lookback_start = require_utc(lookback_start)
        uncertain = [row for row in self.games
                     if row.lower_bound < row.upper_bound
                     and row.resolution in {
                         "source_completion_date_convention", "unresolved_completion_interval"
                     }
                     and not (
                         row.upper_bound < lookback_start
                         or row.lower_bound > cutoff
                         or (row.lower_bound >= lookback_start and row.upper_bound <= cutoff)
                     )]
        if uncertain:
            identifiers = [row.source_game_id for row in sorted(
                uncertain,
                key=lambda row: (row.resolution != "unresolved_completion_interval",
                                 row.source_game_id),
            )]
            preview = ", ".join(identifiers[:25])
            remainder = f" (+{len(identifiers) - 25} more)" if len(identifiers) > 25 else ""
            raise ValueError(
                f"MiLB feature window intersects unresolved completion timing for "
                f"{len(identifiers)} games: {preview}{remainder}"
            )


def _platform_root(snapshot_dir: Path) -> Path:
    resolved = snapshot_dir.resolve()
    if resolved.parent.name != "snapshots" or resolved.parent.parent.name != "milb":
        raise ValueError("MiLB chronology requires a canonical MiLB snapshot path")
    return resolved.parents[2]


def _artifact_from_mapping(value: Mapping[str, Any]) -> RawArtifact:
    try:
        return RawArtifact(**{key: value[key] for key in RawArtifact.__dataclass_fields__})
    except (KeyError, TypeError) as exc:
        raise ValueError("chronology source has an invalid raw artifact binding") from exc


def _verified_raw(store: ImmutableRawStore, value: Mapping[str, Any]) -> tuple[RawArtifact, bytes]:
    declared = _artifact_from_mapping(value)
    actual = store.load(declared.metadata_path)
    if asdict(actual) != asdict(declared):
        raise ValueError("chronology raw artifact differs from its immutable sidecar")
    return actual, store.read(actual)


def _schedule_rows(snapshot_dir: Path) -> tuple[
        dict[str, list[tuple[dict[str, Any], RawArtifact]]], tuple[str, ...]]:
    manifest = json.loads((snapshot_dir / "manifest.json").read_text(encoding="utf-8"))
    store = ImmutableRawStore(_platform_root(snapshot_dir))
    grouped: dict[str, list[tuple[dict[str, Any], RawArtifact]]] = {}
    payload_hashes: set[str] = set()
    for lineage in manifest.get("source_lineages", ()):
        if lineage.get("kind") != "schedule":
            continue
        artifact, payload = _verified_raw(store, lineage)
        parsed = urlparse(artifact.request_url)
        if (artifact.source_id != "mlb_statsapi" or parsed.scheme != "https"
                or parsed.netloc != "statsapi.mlb.com" or parsed.path != "/api/v1/schedule"):
            raise ValueError("MiLB chronology schedule evidence is outside StatsAPI scope")
        scope = lineage.get("request_scope", {})
        if scope.get("kind") != "schedule" or type(scope.get("sport_id")) is not int:
            raise ValueError("MiLB chronology schedule evidence lacks bound request scope")
        try:
            document = json.loads(payload)
            rows = [row for day in document["dates"] for row in day["games"]]
        except (UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError) as exc:
            raise ValueError("MiLB chronology schedule payload is malformed") from exc
        for row in rows:
            game_pk = row.get("gamePk")
            if isinstance(game_pk, bool) or not isinstance(game_pk, (int, str)):
                raise ValueError("MiLB chronology schedule row lacks gamePk")
            grouped.setdefault(str(game_pk), []).append((row, artifact))
        payload_hashes.add(artifact.payload_sha256)
    if not grouped:
        raise ValueError("MiLB chronology requires bound raw schedule evidence")
    return grouped, tuple(sorted(payload_hashes))


def _resolve_bound_path(index_path: Path, platform_root: Path, declared: str) -> Path:
    candidate = Path(declared)
    options = [candidate] if candidate.is_absolute() else [
        platform_root / candidate,
        Path(__file__).resolve().parents[2] / candidate,
        index_path.parent / candidate,
    ]
    matches = {path.resolve() for path in options if path.is_file()}
    if len(matches) != 1:
        raise ValueError(f"chronology index binding is missing or ambiguous: {declared}")
    return next(iter(matches))


def _load_completion_sources(
    platform_root: Path,
    source_indexes: tuple[tuple[Path, str], ...],
) -> tuple[dict[str, tuple[dict[str, Any], RawArtifact]], dict[str, str], tuple[str, ...]]:
    store = ImmutableRawStore(platform_root)
    by_game: dict[str, tuple[dict[str, Any], RawArtifact]] = {}
    bindings: dict[str, str] = {}
    payload_hashes: set[str] = set()
    for supplied_path, supplied_sha in source_indexes:
        path = supplied_path.resolve()
        try:
            path.relative_to(platform_root)
        except ValueError as exc:
            raise ValueError("chronology source index escapes the immutable platform root") from exc
        if str(path) in bindings:
            raise ValueError("chronology contains a duplicate source index")
        payload = path.read_bytes()
        actual_sha = hashlib.sha256(payload).hexdigest()
        if supplied_sha != actual_sha:
            raise ValueError("chronology source index hash differs")
        value = json.loads(payload)
        allowed = {"schema_version", "provenance", "source_vintage", "training_ready",
                   "source_policy", "acquisition_code", "sources"}
        if set(value) != allowed:
            raise ValueError("chronology source index has unsupported fields")
        if (value.get("schema_version") != SOURCE_INDEX_SCHEMA_VERSION
                or value.get("provenance") != "real"
                or value.get("source_vintage") != "retrospective_archived_retrieval"
                or value.get("training_ready") is not False):
            raise ValueError("chronology source index has unsupported provenance")
        for name in ("source_policy", "acquisition_code"):
            ref = value.get(name, {})
            bound = _resolve_bound_path(path, platform_root, str(ref.get("path", "")))
            if hashlib.sha256(bound.read_bytes()).hexdigest() != ref.get("sha256"):
                raise ValueError(f"chronology {name} binding differs")
        for source in value.get("sources", ()):
            scope = source.get("request_scope", {})
            game_pk = scope.get("game_pk")
            if (scope.get("kind") != "live_feed_chronology" or type(game_pk) is not int
                    or type(scope.get("season")) is not int):
                raise ValueError("chronology completion source lacks exact request scope")
            artifact, body = _verified_raw(store, source.get("artifact", {}))
            expected_url = f"https://statsapi.mlb.com/api/v1.1/game/{game_pk}/feed/live"
            if artifact.source_id != "mlb_statsapi" or artifact.request_url != expected_url:
                raise ValueError("chronology completion source URL or provider differs")
            try:
                feed = json.loads(body)
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ValueError("chronology live feed is malformed") from exc
            if str(feed.get("gamePk")) != str(game_pk):
                raise ValueError("chronology live feed has conflicting game identity")
            season = feed.get("gameData", {}).get("game", {}).get("season")
            if str(season) != str(scope["season"]):
                raise ValueError("chronology live feed season differs from request scope")
            key = str(game_pk)
            if key in by_game:
                raise ValueError("chronology has duplicate completion evidence")
            by_game[key] = (feed, artifact)
            payload_hashes.add(artifact.payload_sha256)
        bindings[str(path)] = actual_sha
    return by_game, bindings, tuple(sorted(payload_hashes))


def _source_team_id(value: object) -> str:
    if isinstance(value, Mapping):
        value = value.get("id")
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise ValueError("chronology source team identity is invalid")
    return str(value)


def _terminal_detail(value: Mapping[str, Any]) -> bool:
    status = value.get("status", {})
    detail = str(status.get("detailedState") or "").strip().lower()
    return detail in _TERMINAL and str(status.get("abstractGameState") or "").lower() == "final"


def _project(rows: list[dict[str, Any]], keys: tuple[str, ...]) -> list[dict[str, Any]]:
    return sorted(({key: row.get(key) for key in keys} for row in rows),
                  key=lambda row: json.dumps(row, sort_keys=True, default=str))


def _reconcile_feed(
    snapshot_dir: Path,
    canonical_game: Mapping[str, Any],
    feed: Mapping[str, Any],
    artifact: RawArtifact,
) -> tuple[datetime, datetime, bool, str | None]:
    game_pk = str(canonical_game["source_game_id"])
    game_data = feed.get("gameData", {})
    if not isinstance(game_data, Mapping) or not _terminal_detail(game_data):
        raise ValueError("chronology live feed is not terminal Final evidence")
    game_datetime = game_data.get("datetime", {})
    official = str(game_datetime.get("officialDate") or game_datetime.get("originalDate") or "")
    if official != str(canonical_game["official_date"]):
        raise ValueError("chronology live feed official date conflicts with canonical game")
    teams = game_data.get("teams", {})
    if not isinstance(teams, Mapping):
        raise ValueError("chronology live feed lacks team identity")
    team_rows = pq.read_table(snapshot_dir / "team.parquet").to_pylist()
    team_index = {str(row["source_team_id"]): row for row in team_rows}
    source_sides = {side: _source_team_id(teams.get(side, {})) for side in ("away", "home")}
    try:
        canonical_sides = {side: team_index[source_sides[side]]["team_id"] for side in ("away", "home")}
    except KeyError as exc:
        raise ValueError("chronology live feed team is absent from canonical identity") from exc
    if canonical_sides != {"away": canonical_game["away_team_id"],
                           "home": canonical_game["home_team_id"]}:
        raise ValueError("chronology live feed team identity conflicts with canonical game")
    game = game_data.get("game", {})
    schedule = {
        "gamePk": int(game_pk),
        "season": int(game.get("season")),
        "officialDate": official,
        "gameType": game.get("type", canonical_game.get("game_type", "R")),
        "status": game_data["status"],
        "teams": {side: {"team": {"id": int(source_sides[side])}} for side in ("away", "home")},
    }
    boxscore = feed.get("liveData", {}).get("boxscore", {})
    normalized = normalize_game(schedule, boxscore, team_index=team_index,
                                artifact=asdict(artifact))
    canonical = {
        "game": [dict(canonical_game)],
        "team_game": [row for row in pq.read_table(snapshot_dir / "team_game.parquet").to_pylist()
                      if str(row.get("game_id")) == str(canonical_game["game_id"])],
        "player_game_batting": [row for row in pq.read_table(
            snapshot_dir / "player_game_batting.parquet").to_pylist()
                                if str(row.get("game_id")) == str(canonical_game["game_id"])],
        "player_game_pitching": [row for row in pq.read_table(
            snapshot_dir / "player_game_pitching.parquet").to_pylist()
                                 if str(row.get("game_id")) == str(canonical_game["game_id"])],
    }
    compatibility_manifest_sha256 = None
    for table in canonical:
        produced = normalized[table]
        if table == "game":
            projection = project_legacy_ordinary_final_game_rows(
                snapshot_dir=snapshot_dir,
                canonical_schema=pq.read_schema(snapshot_dir / "game.parquet"),
                canonical_rows=canonical[table],
                replayed_rows=produced,
            )
            if projection is not None:
                produced = list(projection.rows)
                compatibility_manifest_sha256 = projection.profile.manifest_sha256
        keys = tuple(sorted(set(produced[0]) - {"raw_artifact"})) if produced else ()
        if not produced or _project(produced, keys) != _project(canonical[table], keys):
            raise ValueError(f"chronology live feed {table} counts conflict with canonical snapshot")
    plays = feed.get("liveData", {}).get("plays", {}).get("allPlays", ())
    if not isinstance(plays, list) or not plays:
        raise ValueError("chronology live feed lacks completed play chronology")
    indexes = [row.get("about", {}).get("atBatIndex") for row in plays]
    if indexes != list(range(len(plays))):
        raise ValueError("chronology live feed play identity is incomplete or reordered")
    about = [row.get("about", {}) for row in plays]
    if any(row.get("isComplete") is not True or row.get("endTime") is None for row in about):
        raise ValueError("chronology live feed has an incomplete or untimed play")
    endings = [_when(row["endTime"], "play endTime") for row in about]
    # StatsAPI can retain corrected, nonmonotone clocks on earlier plays.  The
    # conservative eligibility boundary is the latest authenticated endTime
    # among the complete, index-contiguous play set, not an assumption that the
    # final atBatIndex owns the latest clock.
    completion = max(endings)
    current = feed.get("liveData", {}).get("plays", {}).get("currentPlay", {}).get("about", {})
    if (current.get("atBatIndex") != indexes[-1] or current.get("isComplete") is not True
            or current.get("endTime") is None):
        raise ValueError("chronology current terminal play conflicts with ordered play history")
    terminal_end = _when(current["endTime"], "current terminal play endTime")
    retrieval = _when(artifact.retrieved_at, "chronology retrieval")
    if completion > retrieval or terminal_end > retrieval:
        raise ValueError(
            "chronology completion or current terminal play follows its authenticated retrieval"
        )
    if terminal_end != endings[-1]:
        raise ValueError(
            "chronology current terminal play endTime conflicts with ordered play history"
        )
    nonmonotone = endings != sorted(endings)
    return completion, terminal_end, nonmonotone, compatibility_manifest_sha256


def _record_boundary(boundaries: dict[str, GameCompletionBoundary],
                     boundary: GameCompletionBoundary) -> None:
    prior = boundaries.get(boundary.game_id)
    if prior is None:
        boundaries[boundary.game_id] = boundary
        return
    semantic_fields = ("source_game_id", "game_id", "official_date", "resolution",
                       "eligibility_at", "lower_bound", "upper_bound",
                       "terminal_play_end_at", "has_nonmonotone_play_end_times")
    if any(getattr(prior, field) != getattr(boundary, field) for field in semantic_fields):
        raise ValueError("chronology conflicts across canonical snapshots")
    boundaries[boundary.game_id] = boundary.model_copy(update={
        "schedule_row_sha256s": tuple(sorted(set(prior.schedule_row_sha256s)
                                              | set(boundary.schedule_row_sha256s))),
        "source_payload_sha256s": tuple(sorted(set(prior.source_payload_sha256s)
                                                | set(boundary.source_payload_sha256s))),
    })


def resolve_milb_feature_chronology(
    snapshots: tuple[Path, ...],
    *,
    source_indexes: tuple[tuple[Path, str], ...] = (),
) -> MiLBFeatureChronology:
    """Resolve final-fact eligibility from explicitly bound raw sources."""
    if not snapshots:
        raise ValueError("MiLB chronology requires at least one snapshot")
    roots = {_platform_root(path) for path in snapshots}
    if len(roots) != 1:
        raise ValueError("MiLB chronology snapshots must share one immutable raw store")
    platform_root = next(iter(roots))
    completion_sources, index_bindings, completion_hashes = _load_completion_sources(
        platform_root, source_indexes)
    all_schedule_hashes: set[str] = set()
    compatibility_manifest_hashes: set[str] = set()
    boundaries: dict[str, GameCompletionBoundary] = {}
    unused_completion_sources = set(completion_sources)
    for snapshot_dir in snapshots:
        grouped, schedule_hashes = _schedule_rows(snapshot_dir)
        all_schedule_hashes.update(schedule_hashes)
        games = pq.read_table(snapshot_dir / "game.parquet").to_pylist()
        team_path = snapshot_dir / "team.parquet"
        team_rows = (pq.read_table(team_path).to_pylist()
                     if games and team_path.exists() and "_empty" not in pq.read_schema(team_path).names
                     else ())
        source_team_index: dict[str, str] = {}
        for team_row in team_rows:
            source_team_id = str(team_row.get("source_team_id") or "")
            canonical_team_id = str(team_row.get("team_id") or "")
            if not source_team_id or not canonical_team_id:
                raise ValueError("canonical MiLB team lacks source identity")
            if (source_team_id in source_team_index
                    and source_team_index[source_team_id] != canonical_team_id):
                raise ValueError("canonical MiLB team source identity conflicts")
            source_team_index[source_team_id] = canonical_team_id
        for canonical_game in games:
            source_game_id = str(canonical_game.get("source_game_id") or "")
            variants = grouped.get(source_game_id)
            if not source_game_id or not variants:
                raise ValueError("canonical MiLB game lacks bound raw schedule identity")
            official_dates = {str(row.get("officialDate")) for row, _artifact in variants}
            side_ids = {
                (_source_team_id(row.get("teams", {}).get("away", {}).get("team", {})),
                 _source_team_id(row.get("teams", {}).get("home", {}).get("team", {})))
                for row, _artifact in variants
            }
            if official_dates != {str(canonical_game["official_date"])} or len(side_ids) != 1:
                raise ValueError(f"raw schedule has conflicting MiLB game identity: {source_game_id}")
            source_away, source_home = next(iter(side_ids))
            try:
                canonical_sides = (source_team_index[source_away], source_team_index[source_home])
            except KeyError as exc:
                raise ValueError("raw schedule team lacks canonical MiLB identity") from exc
            if canonical_sides != (str(canonical_game.get("away_team_id")),
                                   str(canonical_game.get("home_team_id"))):
                raise ValueError("raw schedule team identity conflicts with canonical MiLB game")
            if (canonical_game.get("season") is not None
                    and {str(row.get("season")) for row, _artifact in variants}
                    != {str(canonical_game["season"])}):
                raise ValueError("raw schedule season conflicts with canonical MiLB game")
            if (canonical_game.get("game_type") is not None
                    and {str(row.get("gameType")) for row, _artifact in variants}
                    != {str(canonical_game["game_type"])}):
                raise ValueError("raw schedule game type conflicts with canonical MiLB game")
            terminal_schedule = any(_terminal_detail(row) for row, _artifact in variants)
            no_play = canonical_game.get("is_no_play") is True
            if not terminal_schedule and not no_play:
                raise ValueError(
                    f"canonical final MiLB game lacks terminal schedule evidence: {source_game_id}")
            row_hashes = tuple(sorted({hashlib.sha256(_canonical_bytes(row)).hexdigest()
                                      for row, _artifact in variants}))
            raw_hashes = tuple(sorted({artifact.payload_sha256 for _row, artifact in variants}))
            resume_values: list[datetime] = []
            scheduled_starts: list[datetime] = []
            for row, _artifact in variants:
                if row.get("gameDate") is not None:
                    scheduled_starts.append(_when(row["gameDate"], "schedule gameDate"))
                if row.get("resumeDate") is not None:
                    resume_values.append(_when(row["resumeDate"], "schedule resumeDate"))
                if row.get("resumedFrom") is not None and row.get("gameDate") is not None:
                    resume_values.append(_when(row["gameDate"], "resumed schedule gameDate"))
            if not scheduled_starts:
                raise ValueError("MiLB chronology schedule evidence lacks a game start")
            official_date = date.fromisoformat(str(canonical_game["official_date"])[:10])
            conventional_date = max(official_date, *(value.date() for value in scheduled_starts))
            feed_source = completion_sources.get(source_game_id)
            if no_play:
                if feed_source is not None:
                    raise ValueError("no-play MiLB game cannot bind final-play completion evidence")
                conventional = _official_end(conventional_date)
                boundary = GameCompletionBoundary(source_game_id=source_game_id,
                    game_id=str(canonical_game["game_id"]), official_date=official_date,
                    resolution="source_completion_date_convention", eligibility_at=conventional,
                    lower_bound=conventional, upper_bound=conventional,
                    schedule_row_sha256s=row_hashes, source_payload_sha256s=raw_hashes)
                _record_boundary(boundaries, boundary)
                continue
            if feed_source is not None:
                feed, artifact = feed_source
                completion, terminal_end, nonmonotone, compatibility_manifest_sha = _reconcile_feed(
                    snapshot_dir, canonical_game, feed, artifact)
                if compatibility_manifest_sha is not None:
                    compatibility_manifest_hashes.add(compatibility_manifest_sha)
                conservative = nonmonotone or terminal_end != completion
                lower = max(resume_values) if resume_values else max(scheduled_starts)
                if completion < lower or terminal_end < lower:
                    lifecycle = "resumption" if resume_values else "schedule start"
                    raise ValueError(
                        f"actual completion precedes the known {lifecycle} lower bound")
                boundary = GameCompletionBoundary(source_game_id=source_game_id,
                    game_id=str(canonical_game["game_id"]), official_date=official_date,
                    resolution=("source_supported_conservative_boundary" if conservative else
                                "actual_completion_instant"), eligibility_at=completion,
                    lower_bound=completion, upper_bound=completion,
                    terminal_play_end_at=terminal_end,
                    has_nonmonotone_play_end_times=nonmonotone,
                    schedule_row_sha256s=row_hashes,
                    source_payload_sha256s=tuple(sorted(set(raw_hashes) | {artifact.payload_sha256})))
                unused_completion_sources.discard(source_game_id)
            elif resume_values:
                lower = max(resume_values)
                final_retrievals = [_when(artifact.retrieved_at, "schedule retrieval")
                                    for row, artifact in variants if _terminal_detail(row)]
                upper = min(final_retrievals)
                if upper <= lower:
                    raise ValueError("unresolved completion interval lacks a valid upper bound")
                boundary = GameCompletionBoundary(source_game_id=source_game_id,
                    game_id=str(canonical_game["game_id"]), official_date=official_date,
                    resolution="unresolved_completion_interval", eligibility_at=upper,
                    lower_bound=lower, upper_bound=upper,
                    schedule_row_sha256s=row_hashes, source_payload_sha256s=raw_hashes)
            else:
                conventional = _official_end(conventional_date)
                final_retrievals = [_when(artifact.retrieved_at, "schedule retrieval")
                                    for row, artifact in variants if _terminal_detail(row)]
                upper = min(final_retrievals)
                lower = max(scheduled_starts)
                if upper < lower:
                    raise ValueError("ordinary completion interval lacks a valid upper bound")
                boundary = GameCompletionBoundary(source_game_id=source_game_id,
                    game_id=str(canonical_game["game_id"]), official_date=official_date,
                    resolution="source_completion_date_convention",
                    eligibility_at=min(conventional, upper),
                    lower_bound=lower, upper_bound=upper,
                    schedule_row_sha256s=row_hashes, source_payload_sha256s=raw_hashes)
            _record_boundary(boundaries, boundary)
    if unused_completion_sources:
        raise ValueError("chronology completion source is unbound to a canonical game: "
                         + ", ".join(sorted(unused_completion_sources)))
    return MiLBFeatureChronology(
        resolver_sha256=resolver_sha256(),
        normalizer_sha256=milb_normalizer_sha256(),
        replay_compatibility_sha256=replay_compatibility_sha256(),
        source_indexes=index_bindings,
        schedule_payload_sha256s=tuple(sorted(all_schedule_hashes)),
        completion_payload_sha256s=completion_hashes,
        legacy_compatibility_manifest_sha256s=tuple(
            sorted(compatibility_manifest_hashes)
        ),
        games=tuple(sorted(boundaries.values(), key=lambda row: row.game_id)),
    )


__all__ = [
    "CHRONOLOGY_SCHEMA_VERSION",
    "ChronologyContractBinding",
    "GameCompletionBoundary",
    "MiLBFeatureChronology",
    "resolve_milb_feature_chronology",
    "resolver_sha256",
]
