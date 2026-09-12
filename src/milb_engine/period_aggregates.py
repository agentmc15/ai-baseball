"""Opt-in, team-filtered StatsAPI period aggregate acquisition.

This source representation is deliberately separate from player-game and accepted
season tables.  It proves only complete paging of source-returned positive-stat rows
for one verified team and exact official-date period.  Population, schedule activity,
dated affiliation, and training readiness remain independent contracts.
"""

from __future__ import annotations

import hashlib
import json
import os
from copy import deepcopy
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from typing import Any, Literal, Mapping, Sequence
from urllib.parse import parse_qs, urlencode, urlparse

from baseball_core.paths import contained_path
from baseball_core.storage import ImmutableRawStore, RawArtifact, sha256_bytes
from baseball_core.transport import PolicyTransport, SourcePolicies


SOURCE_ID = "mlb_statsapi"
ENDPOINT_ID = "period_aggregates_by_date_range"
OUTPUT_NAMESPACE = "milb-period-aggregates/v1"
FIRST_SEASON = 2010
LAST_SEASON = 2025
STRUCTURAL_NO_PLAY_SEASON = 2020
ADMITTED_SPORT_IDS = frozenset({11, 12, 13, 14, 16})
HISTORICAL_SHORT_SEASON_SPORT_ID = 15
_HEX64 = frozenset("0123456789abcdef")
_DEFAULT_OVERLAY = Path(__file__).resolve().parents[2] / "config/sources.t18.period_aggregates.v1.json"

HITTING_PRIMITIVES = (
    "gamesPlayed", "plateAppearances", "atBats", "runs", "hits", "doubles",
    "triples", "homeRuns", "rbi", "baseOnBalls", "strikeOuts", "hitByPitch",
    "sacBunts", "sacFlies", "stolenBases", "caughtStealing",
    "groundIntoDoublePlay", "totalBases",
)
PITCHING_PRIMITIVES = (
    "gamesPitched", "gamesStarted", "battersFaced", "hits", "runs", "earnedRuns",
    "homeRuns", "baseOnBalls", "strikeOuts", "hitBatsmen", "wildPitches", "balks",
)


class PeriodAggregateError(ValueError):
    """The aggregate source or its scope failed the additive adapter contract."""


@dataclass(frozen=True)
class PeriodAggregateQuery:
    team_id: int
    sport_id: int
    season: int
    group: Literal["hitting", "pitching"]
    start_date: date
    end_date: date
    page_limit: int = 500

    def __post_init__(self) -> None:
        for name in ("team_id", "sport_id", "season", "page_limit"):
            value = getattr(self, name)
            if type(value) is not int:
                raise PeriodAggregateError(f"{name} must be an integer")
        if self.team_id <= 0 or self.sport_id <= 1:
            raise PeriodAggregateError("period aggregates require positive MiLB team and sport ids")
        if not FIRST_SEASON <= self.season <= LAST_SEASON:
            raise PeriodAggregateError("period season is outside the requested T18 window")
        if self.season == STRUCTURAL_NO_PLAY_SEASON:
            raise PeriodAggregateError("the 2020 affiliated season is structurally unavailable")
        admitted_sports = ADMITTED_SPORT_IDS | (
            {HISTORICAL_SHORT_SEASON_SPORT_ID} if self.season < 2021 else set()
        )
        if self.sport_id not in admitted_sports:
            raise PeriodAggregateError("sport_id is outside the admitted MiLB classification era")
        if self.group not in {"hitting", "pitching"}:
            raise PeriodAggregateError("group must be hitting or pitching")
        if type(self.start_date) is not date or type(self.end_date) is not date:
            raise PeriodAggregateError("period boundaries must be dates")
        if self.start_date > self.end_date:
            raise PeriodAggregateError("period start date follows end date")
        if self.start_date.year != self.season or self.end_date.year != self.season:
            raise PeriodAggregateError("period boundaries must stay within the requested season")
        if not 1 <= self.page_limit <= 500:
            raise PeriodAggregateError("page_limit must be between 1 and the admitted limit 500")


@dataclass(frozen=True)
class VerifiedTeamRef:
    team_id: int
    sport_id: int
    season: int
    catalog_artifact_sha256: str
    catalog_metadata_path: str


@dataclass(frozen=True)
class VerifiedTeamEvidence:
    team_id: int
    team_name: str
    sport_id: int
    season: int
    catalog_artifact_sha256: str
    catalog_metadata_path: str
    catalog_request_url: str
    catalog_retrieved_at: str


@dataclass(frozen=True)
class PeriodAggregatePage:
    offset: int
    limit: int
    payload: bytes
    artifact: RawArtifact


@dataclass(frozen=True)
class PrimitiveCount:
    name: str
    value: int | None


@dataclass(frozen=True)
class PlayerPeriodAggregate:
    schema_version: str
    source_id: str
    source_period_semantics: str
    group: Literal["hitting", "pitching"]
    player_id: int
    player_name: str
    team_id: int
    team_name: str
    sport_id: int
    league_id: int | None
    league_name: str | None
    season: int
    game_type: str
    start_date: str
    end_date: str
    position_code: str | None
    position_name: str | None
    pitching_outs: int | None
    primitive_counts: tuple[PrimitiveCount, ...]
    missing_primitives: tuple[str, ...]

    def count(self, name: str) -> int | None:
        for primitive in self.primitive_counts:
            if primitive.name == name:
                return primitive.value
        raise KeyError(name)


@dataclass(frozen=True)
class PageEvidence:
    offset: int
    requested_limit: int
    observed_rows: int
    source_total_splits: int | None
    raw_payload_sha256: str
    raw_metadata_path: str
    request_url: str
    retrieved_at: str
    source_revision: str


@dataclass(frozen=True)
class PeriodAggregateManifest:
    schema_version: str
    source_id: str
    endpoint_id: str
    output_namespace: str
    table: str
    query: PeriodAggregateQuery
    verified_team: VerifiedTeamEvidence
    registry_overlay_sha256: str
    producer_code_sha256: str
    requested_offsets: tuple[int, ...]
    pages: tuple[PageEvidence, ...]
    source_total_splits: int | None
    normalized_unique_rows: int
    response_pagination_complete: bool
    source_empty: bool
    population_complete: bool
    schedule_activity_status: str
    dated_affiliation_status: str
    training_ready: bool
    completeness_statement: str


@dataclass(frozen=True)
class PeriodAggregateCollection:
    rows: tuple[PlayerPeriodAggregate, ...]
    manifest: PeriodAggregateManifest


@dataclass(frozen=True)
class StoredPeriodAggregate:
    collection_id: str
    rows_path: str
    rows_sha256: str
    manifest_path: str
    manifest_sha256: str
    row_count: int


def _is_sha256(value: object) -> bool:
    return isinstance(value, str) and len(value) == 64 and set(value) <= _HEX64


def _json_bytes(value: Any) -> bytes:
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode()


def _load_json_object(payload: bytes, label: str) -> Mapping[str, Any]:
    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise PeriodAggregateError(f"{label} contains duplicate JSON key {key!r}")
            result[key] = value
        return result

    try:
        value = json.loads(payload, object_pairs_hook=unique, parse_constant=lambda token: (_ for _ in ()).throw(ValueError(token)))
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        if isinstance(exc, PeriodAggregateError):
            raise
        raise PeriodAggregateError(f"{label} is not strict JSON") from exc
    if not isinstance(value, Mapping):
        raise PeriodAggregateError(f"{label} root must be an object")
    return value


def _verify_payload(artifact: RawArtifact, payload: bytes, label: str) -> None:
    if artifact.source_id != SOURCE_ID:
        raise PeriodAggregateError(f"{label} belongs to the wrong source")
    if artifact.byte_count != len(payload) or artifact.payload_sha256 != sha256_bytes(payload):
        raise PeriodAggregateError(f"{label} payload bytes do not match immutable raw metadata")
    if not artifact.metadata_path or not artifact.payload_path or not artifact.retrieved_at:
        raise PeriodAggregateError(f"{label} raw metadata is incomplete")


def _single_query(url: str, *, path: str) -> dict[str, str]:
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname != "statsapi.mlb.com" or parsed.port not in {None, 443} or parsed.path != path:
        raise PeriodAggregateError("raw request URL is outside the admitted StatsAPI path")
    values = parse_qs(parsed.query, keep_blank_values=True)
    if any(len(items) != 1 for items in values.values()):
        raise PeriodAggregateError("raw request URL contains repeated query parameters")
    return {key: items[0] for key, items in values.items()}


def verify_team_catalog(
    store: ImmutableRawStore, query: PeriodAggregateQuery, reference: VerifiedTeamRef
) -> VerifiedTeamEvidence:
    """Authenticate team membership against an archived official team-season catalog."""
    if (reference.team_id, reference.sport_id, reference.season) != (
        query.team_id, query.sport_id, query.season,
    ):
        raise PeriodAggregateError("verified team reference does not match aggregate query")
    if not _is_sha256(reference.catalog_artifact_sha256):
        raise PeriodAggregateError("verified team reference requires a SHA-256 catalog binding")
    try:
        artifact = store.load(reference.catalog_metadata_path)
        payload = store.read(artifact)
    except Exception as exc:
        raise PeriodAggregateError("verified team catalog failed immutable raw replay") from exc
    if artifact.payload_sha256 != reference.catalog_artifact_sha256:
        raise PeriodAggregateError("verified team reference hash differs from archived catalog")
    _verify_payload(artifact, payload, "team catalog")
    parameters = _single_query(artifact.request_url, path="/api/v1/teams")
    if parameters.get("sportId") != str(query.sport_id) or parameters.get("season") != str(query.season):
        raise PeriodAggregateError("team catalog request scope differs from aggregate query")
    if set(parameters) - {"sportId", "season", "hydrate"}:
        raise PeriodAggregateError("team catalog request contains unsupported filters")
    body = _load_json_object(payload, "team catalog")
    teams = body.get("teams")
    if not isinstance(teams, list) or not teams:
        raise PeriodAggregateError("team catalog must contain a nonempty team enumeration")
    seen: set[int] = set()
    matched: Mapping[str, Any] | None = None
    for team in teams:
        if not isinstance(team, Mapping):
            raise PeriodAggregateError("team catalog contains a non-object team")
        team_id = team.get("id")
        if type(team_id) is not int or team_id <= 0 or team_id in seen:
            raise PeriodAggregateError("team catalog contains invalid or duplicate team ids")
        seen.add(team_id)
        sport = team.get("sport")
        if str(team.get("season")) != str(query.season) or not isinstance(sport, Mapping) or sport.get("id") != query.sport_id:
            raise PeriodAggregateError("team catalog contains a wrong-scope team")
        if team_id == query.team_id:
            matched = team
    if matched is None:
        raise PeriodAggregateError("requested team is absent from the verified source catalog")
    team_name = matched.get("name")
    if not isinstance(team_name, str) or not team_name:
        raise PeriodAggregateError("verified team is missing its source name")
    return VerifiedTeamEvidence(
        team_id=query.team_id,
        team_name=team_name,
        sport_id=query.sport_id,
        season=query.season,
        catalog_artifact_sha256=artifact.payload_sha256,
        catalog_metadata_path=artifact.metadata_path,
        catalog_request_url=artifact.request_url,
        catalog_retrieved_at=artifact.retrieved_at,
    )


def _expected_page_parameters(query: PeriodAggregateQuery, offset: int) -> dict[str, str]:
    return {
        "stats": "byDateRange", "group": query.group, "season": str(query.season),
        "sportIds": str(query.sport_id), "teamId": str(query.team_id), "gameType": "R",
        "playerPool": "ALL", "limit": str(query.page_limit), "offset": str(offset),
        "startDate": query.start_date.isoformat(), "endDate": query.end_date.isoformat(),
    }


def _page_block(page: PeriodAggregatePage, query: PeriodAggregateQuery) -> tuple[Mapping[str, Any], list[Any], int | None]:
    if type(page.offset) is not int or type(page.limit) is not int or page.limit != query.page_limit:
        raise PeriodAggregateError("page evidence has invalid offset or limit")
    _verify_payload(page.artifact, page.payload, f"page offset {page.offset}")
    if _single_query(page.artifact.request_url, path="/api/v1/stats") != _expected_page_parameters(query, page.offset):
        raise PeriodAggregateError("raw period page request scope differs from its query")
    body = _load_json_object(page.payload, f"page offset {page.offset}")
    blocks = body.get("stats")
    if not isinstance(blocks, list) or len(blocks) != 1 or not isinstance(blocks[0], Mapping):
        raise PeriodAggregateError("period page must contain exactly one statistics block")
    block = blocks[0]
    type_value, group_value = block.get("type"), block.get("group")
    if not isinstance(type_value, Mapping) or type_value.get("displayName") != "byDateRange":
        raise PeriodAggregateError("period page is not a byDateRange response")
    if not isinstance(group_value, Mapping) or group_value.get("displayName") != query.group:
        raise PeriodAggregateError("period page group differs from the requested group")
    if "playerPool" in block and block.get("playerPool") != "ALL":
        raise PeriodAggregateError("period page player pool is not ALL")
    splits = block.get("splits")
    if not isinstance(splits, list) or len(splits) > query.page_limit:
        raise PeriodAggregateError("period page splits are absent or exceed the admitted page limit")
    total = block.get("totalSplits")
    if total is not None and (type(total) is not int or total < 0):
        raise PeriodAggregateError("period page totalSplits must be a nonnegative integer or null")
    return block, splits, total


def _required_count(stat: Mapping[str, Any], name: str) -> int | None:
    if name not in stat:
        raise PeriodAggregateError(f"source row is missing required primitive {name}")
    value = stat[name]
    if value is not None and (type(value) is not int or value < 0):
        raise PeriodAggregateError(f"primitive {name} must be a nonnegative integer or null")
    return value


def _positive_int(value: object, name: str) -> int:
    if type(value) is not int or value <= 0:
        raise PeriodAggregateError(f"{name} must be a positive integer")
    return value


def _optional_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value:
        raise PeriodAggregateError(f"{name} must be null or a nonempty string")
    return value


def _pitching_outs(stat: Mapping[str, Any]) -> int:
    outs = _required_count(stat, "outs")
    if outs is None:
        raise PeriodAggregateError("pitching outs cannot be null")
    supplied = stat.get("outsPitched")
    if supplied is not None and (type(supplied) is not int or supplied < 0 or supplied != outs):
        raise PeriodAggregateError("outsPitched is invalid or inconsistent with outs")
    innings = stat.get("inningsPitched")
    if innings is not None:
        if not isinstance(innings, str) or "." not in innings:
            raise PeriodAggregateError("inningsPitched must use baseball innings notation")
        whole, fraction = innings.rsplit(".", 1)
        if not whole.isdigit() or fraction not in {"0", "1", "2"} or int(whole) * 3 + int(fraction) != outs:
            raise PeriodAggregateError("inningsPitched is inconsistent with explicit pitching outs")
    return outs


def _normalize_split(split: Any, query: PeriodAggregateQuery, verified_team: VerifiedTeamEvidence) -> PlayerPeriodAggregate:
    if not isinstance(split, Mapping):
        raise PeriodAggregateError("period split must be an object")
    if str(split.get("season")) != str(query.season):
        raise PeriodAggregateError("period split season differs from request")
    player, team, sport, stat = split.get("player"), split.get("team"), split.get("sport"), split.get("stat")
    if not all(isinstance(item, Mapping) for item in (player, team, sport, stat)):
        raise PeriodAggregateError("period split lacks player, team, sport, or stat identity")
    player_id = _positive_int(player.get("id"), "player id")
    if team.get("id") != query.team_id or sport.get("id") != query.sport_id:
        raise PeriodAggregateError("period split team or sport differs from request")
    team_name = team.get("name")
    if team_name != verified_team.team_name:
        raise PeriodAggregateError("period split team identity differs from verified catalog")
    num_teams = split.get("numTeams")
    if num_teams is not None and (type(num_teams) is not int or num_teams != 1):
        raise PeriodAggregateError("multi-team aggregate is ambiguous and cannot enter a team period")
    player_name = player.get("fullName")
    if not isinstance(player_name, str) or not player_name:
        raise PeriodAggregateError("period split is missing player name")
    league = split.get("league")
    if league is not None and not isinstance(league, Mapping):
        raise PeriodAggregateError("period split league must be an object or null")
    league_id = None if league is None else league.get("id")
    if league_id is not None and (type(league_id) is not int or league_id <= 0):
        raise PeriodAggregateError("period split league id is invalid")
    position = split.get("position")
    if position is not None and not isinstance(position, Mapping):
        raise PeriodAggregateError("period split position must be an object or null")
    names = HITTING_PRIMITIVES if query.group == "hitting" else PITCHING_PRIMITIVES
    primitives = tuple(PrimitiveCount(name, _required_count(stat, name)) for name in names)
    pitching_outs = None if query.group == "hitting" else _pitching_outs(stat)
    return PlayerPeriodAggregate(
        schema_version="player_period_aggregate_v1", source_id=SOURCE_ID,
        source_period_semantics="official_date_inclusive_byDateRange_retrospective",
        group=query.group, player_id=player_id, player_name=player_name,
        team_id=query.team_id, team_name=team_name, sport_id=query.sport_id,
        league_id=league_id, league_name=None if league is None else _optional_text(league.get("name"), "league name"),
        season=query.season, game_type="R", start_date=query.start_date.isoformat(),
        end_date=query.end_date.isoformat(),
        position_code=None if position is None else _optional_text(position.get("code"), "position code"),
        position_name=None if position is None else _optional_text(position.get("name"), "position name"),
        pitching_outs=pitching_outs, primitive_counts=primitives,
        missing_primitives=tuple(item.name for item in primitives if item.value is None),
    )


def normalize_period_aggregate_pages(
    *, query: PeriodAggregateQuery, verified_team: VerifiedTeamEvidence,
    pages: Sequence[PeriodAggregatePage], registry_overlay_sha256: str,
) -> PeriodAggregateCollection:
    """Purely normalize verified page bytes; it never invents games or population rows."""
    if not _is_sha256(registry_overlay_sha256):
        raise PeriodAggregateError("normalization requires a registry overlay SHA-256")
    if (verified_team.team_id, verified_team.sport_id, verified_team.season) != (
        query.team_id, query.sport_id, query.season,
    ) or not _is_sha256(verified_team.catalog_artifact_sha256):
        raise PeriodAggregateError("verified team evidence differs from aggregate query")
    if not pages:
        raise PeriodAggregateError("period normalization requires at least one raw page")
    expected_offset = 0
    source_total: int | None = None
    rows: list[PlayerPeriodAggregate] = []
    evidence: list[PageEvidence] = []
    raw_hashes: set[str] = set()
    terminated = False
    for page in pages:
        if terminated or page.offset != expected_offset:
            raise PeriodAggregateError("period pages are missing, out of order, or continue past terminal evidence")
        _block, splits, total = _page_block(page, query)
        if page.artifact.payload_sha256 in raw_hashes:
            raise PeriodAggregateError("period pages reuse a raw payload")
        raw_hashes.add(page.artifact.payload_sha256)
        if total is None:
            if splits or page.offset != 0:
                raise PeriodAggregateError("nonempty or later period page lacks totalSplits")
        elif source_total is None:
            source_total = total
        elif total != source_total:
            raise PeriodAggregateError("period pagination reports inconsistent totals")
        if source_total is not None and len(rows) + len(splits) > source_total:
            raise PeriodAggregateError("period pages contain more rows than source total")
        if source_total is not None and len(rows) + len(splits) < source_total and len(splits) != query.page_limit:
            raise PeriodAggregateError("period pagination ended a page before the reported total")
        rows.extend(_normalize_split(split, query, verified_team) for split in splits)
        evidence.append(PageEvidence(
            offset=page.offset, requested_limit=page.limit, observed_rows=len(splits),
            source_total_splits=total, raw_payload_sha256=page.artifact.payload_sha256,
            raw_metadata_path=page.artifact.metadata_path, request_url=page.artifact.request_url,
            retrieved_at=page.artifact.retrieved_at, source_revision=page.artifact.source_revision,
        ))
        terminated = (source_total is None and not splits) or (source_total is not None and len(rows) == source_total)
        expected_offset += query.page_limit
    if not terminated:
        raise PeriodAggregateError("period pages lack terminal pagination evidence")
    keys = [(row.player_id, row.team_id, row.group, row.start_date, row.end_date) for row in rows]
    if len(keys) != len(set(keys)):
        raise PeriodAggregateError("period response repeats a player within team/group/exact-period")
    rows.sort(key=lambda row: (row.player_id, row.team_id))
    producer_hash = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    source_empty = not rows
    manifest = PeriodAggregateManifest(
        schema_version="milb_period_aggregate_manifest_v1", source_id=SOURCE_ID,
        endpoint_id=ENDPOINT_ID, output_namespace=OUTPUT_NAMESPACE,
        table=f"player_period_{'batting' if query.group == 'hitting' else 'pitching'}",
        query=query, verified_team=verified_team, registry_overlay_sha256=registry_overlay_sha256,
        producer_code_sha256=producer_hash, requested_offsets=tuple(page.offset for page in pages),
        pages=tuple(evidence), source_total_splits=source_total,
        normalized_unique_rows=len(rows), response_pagination_complete=True, source_empty=source_empty,
        population_complete=False, schedule_activity_status="not_evaluated_separate_schedule_required",
        dated_affiliation_status="not_evaluated_separate_identity_required", training_ready=False,
        completeness_statement=(
            "source returned no splits; this does not prove no activity or zero workload"
            if source_empty else
            "complete source paging for positive-stat rows in one verified team/group/date period; not population proof"
        ),
    )
    return PeriodAggregateCollection(tuple(rows), manifest)


def _load_overlay(path: Path) -> tuple[SourcePolicies, str, int]:
    overlay_bytes = path.read_bytes()
    overlay = _load_json_object(overlay_bytes, "period aggregate source overlay")
    if overlay.get("schema_version") != "1.0.0" or overlay.get("mode") != "exploratory_opt_in":
        raise PeriodAggregateError("period aggregate overlay must be version 1.0.0 and opt-in")
    admission, extends, endpoint, contract = (
        overlay.get("admission"), overlay.get("extends"), overlay.get("endpoint"), overlay.get("query_contract")
    )
    if not all(isinstance(item, Mapping) for item in (admission, extends, endpoint, contract)):
        raise PeriodAggregateError("period aggregate overlay is structurally incomplete")
    if (admission.get("eligible_for_training") is not False or admission.get("training_ready") is not False
            or admission.get("eligible_for_acquisition") is not True):
        raise PeriodAggregateError("period aggregate overlay must remain acquisition-only and not training ready")
    if extends.get("source_id") != SOURCE_ID or endpoint.get("id") != ENDPOINT_ID:
        raise PeriodAggregateError("period aggregate overlay extends the wrong source or endpoint")
    if contract.get("stats") != "byDateRange" or contract.get("team_filter_required") is not True:
        raise PeriodAggregateError("period aggregate overlay does not require team-filtered byDateRange")
    maximum_pages = contract.get("maximum_pages_per_team_group_period")
    if type(maximum_pages) is not int or not 1 <= maximum_pages <= 100:
        raise PeriodAggregateError("period aggregate overlay requires a bounded page maximum")
    base_relative = extends.get("path")
    if not isinstance(base_relative, str) or Path(base_relative).is_absolute() or ".." in Path(base_relative).parts:
        raise PeriodAggregateError("period aggregate overlay base path is unsafe")
    repository_root = path.resolve().parent.parent
    base_path = contained_path(repository_root, base_relative)
    base_bytes = base_path.read_bytes()
    if not _is_sha256(extends.get("sha256")) or sha256_bytes(base_bytes) != extends.get("sha256"):
        raise PeriodAggregateError("period aggregate overlay base registry hash differs")
    base = _load_json_object(base_bytes, "base source registry")
    merged = deepcopy(base)
    sources = merged.get("sources")
    if not isinstance(sources, list):
        raise PeriodAggregateError("base source registry has no sources")
    matches = [source for source in sources if isinstance(source, Mapping) and source.get("id") == SOURCE_ID]
    if len(matches) != 1:
        raise PeriodAggregateError("base source registry does not uniquely contain MLB StatsAPI")
    source = matches[0]
    endpoints = source.get("endpoints")
    if not isinstance(endpoints, list) or any(item.get("id") == ENDPOINT_ID for item in endpoints if isinstance(item, Mapping)):
        raise PeriodAggregateError("period aggregate endpoint conflicts with the frozen base registry")
    endpoints.append(deepcopy(endpoint))
    try:
        policies = SourcePolicies(merged)
        policies.admit(SOURCE_ID, ENDPOINT_ID, "https://statsapi.mlb.com/api/v1/stats")
    except Exception as exc:
        raise PeriodAggregateError("period aggregate endpoint policy is not transport-admissible") from exc
    return policies, sha256_bytes(overlay_bytes), maximum_pages


class PeriodAggregateClient:
    """Fetch complete raw pages for one explicit verified team period."""

    def __init__(
        self, transport: PolicyTransport, *, registry_overlay_sha256: str,
        maximum_pages: int, refresh: bool = False,
    ):
        self.transport = transport
        self.registry_overlay_sha256 = registry_overlay_sha256
        self.maximum_pages = maximum_pages
        self.refresh = refresh
        self._latest_by_url: dict[str, RawArtifact] = {}
        raw_root = transport.store.root / "raw" / SOURCE_ID
        if raw_root.is_dir():
            for path in raw_root.rglob("*.json"):
                try:
                    # Sidecar text is only a cheap candidate prefilter.  The raw store
                    # authenticates every selected candidate before it enters the cache.
                    candidate = json.loads(path.read_text(encoding="utf-8"))
                    if urlparse(candidate.get("request_url", "")).path != "/api/v1/stats":
                        continue
                    artifact = transport.store.load(path.relative_to(transport.store.root))
                except Exception:
                    continue
                prior = self._latest_by_url.get(artifact.request_url)
                if prior is None or artifact.retrieved_at > prior.retrieved_at:
                    self._latest_by_url[artifact.request_url] = artifact

    @classmethod
    def create(
        cls, *, root: Path, overlay_path: Path, offline: bool = False, refresh: bool = False,
    ) -> "PeriodAggregateClient":
        if offline and refresh:
            raise PeriodAggregateError("offline refresh requires online mode")
        policies, overlay_hash, maximum_pages = _load_overlay(overlay_path)
        return cls(
            PolicyTransport(policies, ImmutableRawStore(root), offline=offline),
            registry_overlay_sha256=overlay_hash, maximum_pages=maximum_pages, refresh=refresh,
        )

    def _fetch_page(self, query: PeriodAggregateQuery, offset: int) -> PeriodAggregatePage:
        parameters = _expected_page_parameters(query, offset)
        url = f"https://statsapi.mlb.com/api/v1/stats?{urlencode(parameters)}"
        cached = self._latest_by_url.get(url)
        result = self.transport.fetch(
            SOURCE_ID, ENDPOINT_ID, url,
            cache_metadata=None if self.refresh or cached is None else cached.metadata_path,
        )
        self._latest_by_url[url] = result.artifact
        return PeriodAggregatePage(offset, query.page_limit, result.payload, result.artifact)

    def collect(self, query: PeriodAggregateQuery, verified_team: VerifiedTeamRef) -> PeriodAggregateCollection:
        team_evidence = verify_team_catalog(self.transport.store, query, verified_team)
        pages: list[PeriodAggregatePage] = []
        observed = 0
        source_total: int | None = None
        for page_index in range(self.maximum_pages):
            page = self._fetch_page(query, page_index * query.page_limit)
            _, splits, total = _page_block(page, query)
            pages.append(page)
            if total is not None:
                if source_total is None:
                    source_total = total
                elif total != source_total:
                    raise PeriodAggregateError("period pagination reports inconsistent totals")
            observed += len(splits)
            if (total is None and not splits) or (source_total is not None and observed == source_total):
                break
            if not splits or source_total is None or observed > source_total:
                raise PeriodAggregateError("period pagination cannot reach its reported terminal total")
        else:
            raise PeriodAggregateError("period collection exceeded its admitted page maximum")
        return normalize_period_aggregate_pages(
            query=query, verified_team=team_evidence, pages=pages,
            registry_overlay_sha256=self.registry_overlay_sha256,
        )


def _row_dict(row: PlayerPeriodAggregate) -> dict[str, Any]:
    value = asdict(row)
    value["primitive_counts"] = {item.name: item.value for item in row.primitive_counts}
    return value


def _manifest_dict(manifest: PeriodAggregateManifest) -> dict[str, Any]:
    value = asdict(manifest)
    value["query"]["start_date"] = manifest.query.start_date.isoformat()
    value["query"]["end_date"] = manifest.query.end_date.isoformat()
    return value


def _write_immutable(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("xb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
    except FileExistsError:
        if path.read_bytes() != data:
            raise PeriodAggregateError(f"immutable period artifact already exists with different bytes: {path}")


def persist_period_aggregate_collection(
    root: Path, collection: PeriodAggregateCollection, *, overlay_path: Path | None = None,
) -> StoredPeriodAggregate:
    """Replay all raw evidence, then persist into the isolated period namespace."""
    root = root.resolve(strict=False)
    _policies, admitted_overlay_hash, _maximum_pages = _load_overlay(overlay_path or _DEFAULT_OVERLAY)
    if collection.manifest.registry_overlay_sha256 != admitted_overlay_hash:
        raise PeriodAggregateError("collection registry hash differs from the admitted period overlay")
    store = ImmutableRawStore(root)
    team = collection.manifest.verified_team
    verified_team = verify_team_catalog(
        store,
        collection.manifest.query,
        VerifiedTeamRef(
            team_id=team.team_id, sport_id=team.sport_id, season=team.season,
            catalog_artifact_sha256=team.catalog_artifact_sha256,
            catalog_metadata_path=team.catalog_metadata_path,
        ),
    )
    replay_pages: list[PeriodAggregatePage] = []
    for evidence in collection.manifest.pages:
        try:
            raw = store.load(evidence.raw_metadata_path)
            payload = store.read(raw)
        except Exception as exc:
            raise PeriodAggregateError("period persistence could not replay a raw page") from exc
        if raw.payload_sha256 != evidence.raw_payload_sha256:
            raise PeriodAggregateError("period manifest raw hash differs from archived page")
        replay_pages.append(PeriodAggregatePage(evidence.offset, evidence.requested_limit, payload, raw))
    replayed = normalize_period_aggregate_pages(
        query=collection.manifest.query, verified_team=verified_team, pages=replay_pages,
        registry_overlay_sha256=admitted_overlay_hash,
    )
    if replayed != collection:
        raise PeriodAggregateError("period collection differs from authenticated raw replay")
    rows_bytes = _json_bytes([_row_dict(row) for row in collection.rows])
    rows_hash = sha256_bytes(rows_bytes)
    base_manifest = _manifest_dict(collection.manifest)
    identity = sha256_bytes(_json_bytes({"manifest": base_manifest, "rows_sha256": rows_hash}))
    collection_id = identity[:24]
    query = collection.manifest.query
    directory = contained_path(
        root,
        Path(OUTPUT_NAMESPACE) / f"sport={query.sport_id}" / f"season={query.season}"
        / f"team={query.team_id}" / f"group={query.group}"
        / f"period={query.start_date.isoformat()}_{query.end_date.isoformat()}" / collection_id,
    )
    rows_path = directory / "rows.json"
    manifest_path = directory / "manifest.json"
    manifest_value = {
        **base_manifest, "collection_id": collection_id,
        "artifacts": [{"path": "rows.json", "sha256": rows_hash, "row_count": len(collection.rows)}],
    }
    manifest_bytes = _json_bytes(manifest_value)
    _write_immutable(rows_path, rows_bytes)
    _write_immutable(manifest_path, manifest_bytes)
    return StoredPeriodAggregate(
        collection_id=collection_id,
        rows_path=str(rows_path.relative_to(root)), rows_sha256=rows_hash,
        manifest_path=str(manifest_path.relative_to(root)),
        manifest_sha256=sha256_bytes(manifest_bytes), row_count=len(collection.rows),
    )


__all__ = [
    "ADMITTED_SPORT_IDS", "ENDPOINT_ID", "HISTORICAL_SHORT_SEASON_SPORT_ID",
    "HITTING_PRIMITIVES", "OUTPUT_NAMESPACE", "PITCHING_PRIMITIVES",
    "PageEvidence", "PeriodAggregateClient", "PeriodAggregateCollection",
    "PeriodAggregateError", "PeriodAggregateManifest", "PeriodAggregatePage",
    "PeriodAggregateQuery", "PlayerPeriodAggregate", "PrimitiveCount", "StoredPeriodAggregate",
    "VerifiedTeamEvidence", "VerifiedTeamRef", "normalize_period_aggregate_pages",
    "persist_period_aggregate_collection", "verify_team_catalog",
]
