"""StatsAPI normalization for affiliated minor-league universals.

MiLB discovery, classification eras, roster population, and coverage have different
completeness semantics from MLB, so this module deliberately does not import mlb_engine.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import hashlib
from pathlib import Path
from typing import Any, Collection, Iterable, Mapping
from urllib.parse import urlencode

from baseball_core.identity import AffiliationRegistry, stable_internal_id
from baseball_core.storage import ImmutableRawStore
from baseball_core.transport import PolicyTransport, SourcePolicies

SOURCE_ID = "mlb_statsapi"
TEAM_ENDPOINT = SCHEDULE_ENDPOINT = "sports_teams_schedule"
ROSTER_ENDPOINT = "rosters_transactions_people"
GAME_ENDPOINT = "game_feed_boxscore"
ADMITTED_FIRST_SEASON, ADMITTED_LAST_SEASON = 2010, 2025
NO_PLAY_SEASONS = {2020: {"state": "structurally_unavailable", "reason": "cancelled_affiliated_season",
    "evidence_url": "https://www.milb.com/news/2020-minor-league-baseball-season-canceled",
    "evidence_date": "2020-06-30"}}

class MilbIngestError(ValueError):
    pass

class IncompleteMilbPayload(MilbIngestError):
    pass

@dataclass(frozen=True)
class ScheduleSelection:
    game: Mapping[str, Any]
    source_refs: tuple[Mapping[str, Any], ...]

@dataclass(frozen=True)
class ScheduleResolution:
    selected: tuple[ScheduleSelection, ...]
    evidence: tuple[dict[str, Any], ...]
    pending: tuple[dict[str, Any], ...]

@dataclass(frozen=True)
class LevelSpec:
    sport_id: int
    canonical_level: str

LEVEL_SPECS = (LevelSpec(11, "AAA"), LevelSpec(12, "AA"), LevelSpec(13, "High-A"),
               LevelSpec(14, "Single-A"), LevelSpec(16, "Rookie"))
SPORT_LEVELS = {row.sport_id: row.canonical_level for row in LEVEL_SPECS}

def level_map(level_specs: Iterable[LevelSpec] | None = None) -> dict[int, str]:
    """Build an adapter-local map; omission preserves the accepted T08 classes."""
    specs = tuple(level_specs) if level_specs is not None else LEVEL_SPECS
    mapping = {row.sport_id: row.canonical_level for row in specs}
    if not mapping or len(mapping) != len(specs):
        raise MilbIngestError("level specs require unique nonempty sport identifiers")
    return mapping

def load_level_specs(path: Path) -> tuple[LevelSpec, ...]:
    """Load a versioned opt-in mapping without changing accepted defaults."""
    value = json.loads(path.read_text(encoding="utf-8"))
    if value.get("schema_version") != "1.0.0" or value.get("mode") != "historical_opt_in":
        raise MilbIngestError("historical level mapping must be schema 1.0.0 and opt-in")
    base = (Path(__file__).resolve().parents[2] / "config/identity_mappings.json").read_bytes()
    if __import__("hashlib").sha256(base).hexdigest() != value.get("base_identity_sha256"):
        raise MilbIngestError("historical level mapping base identity hash differs")
    rows = value.get("sports")
    if not isinstance(rows, list) or any(not isinstance(row, Mapping) for row in rows):
        raise MilbIngestError("historical level mapping requires sports objects")
    declared = tuple(LevelSpec(row.get("sport_id"), row.get("level_id")) for row in rows)
    level_map(declared)
    if any(type(row.sport_id) is not int or not isinstance(row.canonical_level, str) or not row.canonical_level for row in declared):
        raise MilbIngestError("historical level specs require integer ids and nonempty levels")
    expected = {(1, "MLB"), (11, "AAA"), (12, "AA"), (13, "High-A"),
                (14, "Single-A"), (15, "ShortSeasonA"), (16, "Rookie")}
    if {(row.sport_id, row.canonical_level) for row in declared} != expected:
        raise MilbIngestError("historical mapping may only add sport 15 ShortSeasonA to accepted mappings")
    return tuple(row for row in declared if row.sport_id != 1)

def validate_admitted_window(seasons: Iterable[int], cutoff: date) -> tuple[int, ...]:
    admitted = tuple(sorted(set(seasons)))
    if not admitted:
        raise MilbIngestError("MiLB ingest requires explicit nonempty seasons")
    if any(type(year) is not int or not ADMITTED_FIRST_SEASON <= year <= ADMITTED_LAST_SEASON for year in admitted):
        raise MilbIngestError(f"MiLB seasons must stay within T02's tested {ADMITTED_FIRST_SEASON}-{ADMITTED_LAST_SEASON} window")
    if cutoff > date(ADMITTED_LAST_SEASON, 12, 31):
        raise MilbIngestError("MiLB cutoff exceeds T02's tested window")
    return admitted

def classification_era(season: int) -> str:
    return "pre_2021_structure" if season <= 2020 else "post_2021_reorganization"

def canonical_level(*, sport_id: int, season: int, classification: object = None,
                    league_name: object = None, team_name: object = None,
                    level_specs: Iterable[LevelSpec] | None = None) -> str:
    """Map effective-season labels without applying today's names backward."""
    sport_levels = level_map(level_specs)
    if sport_id not in sport_levels:
        raise MilbIngestError(f"sport {sport_id} is not in the admitted MiLB set")
    if sport_id == 15 and season > 2020:
        raise MilbIngestError("ShortSeasonA is a historical classification through 2020")
    text = " ".join(str(value).lower() for value in (classification, league_name, team_name) if isinstance(value, str))
    if sport_id == 16:
        candidates = set()
        if "dominican" in text or " dsl" in f" {text}" or text.startswith("dsl"):
            candidates.add("DSL")
        if any(token in text for token in ("complex", "arizona league", "gulf coast league", " acl", " fcl")):
            candidates.add("Complex")
        if candidates == {"DSL"}:
            return "DSL"
        if candidates == {"Complex"}:
            return "Complex"
        return "Rookie"
    return sport_levels[sport_id]

def _level_with_affiliation(source_level: str, affiliation_level: str | None) -> str:
    """Keep a source-backed Rookie subtype unless dated identity is more specific."""
    if affiliation_level == "Rookie" and source_level in {"Complex", "DSL"}:
        return source_level
    return affiliation_level or source_level

def _source_team_level(team: Mapping[str, Any], *, season: int) -> str:
    """Rebuild source level evidence; incomplete or stale context stays generic."""
    if team.get("season") != season or type(team.get("sport_id")) is not int:
        return "Rookie"
    try:
        return canonical_level(
            sport_id=team["sport_id"], season=season,
            classification=team.get("source_classification"),
            league_name=team.get("league_name"), team_name=team.get("team_name"),
        )
    except MilbIngestError:
        return "Rookie"

def canonical_level_with_affiliation(
        team: Mapping[str, Any], *, season: int, affiliation_level: str | None) -> str:
    """Reconcile dated identity with independently reproducible source level evidence."""
    source_level = (_source_team_level(team, season=season)
                    if affiliation_level == "Rookie" else "Rookie")
    return _level_with_affiliation(source_level, affiliation_level)

def _has_dated_affiliation_gap(
        team: Mapping[str, Any], registry: AffiliationRegistry | None, effective: Any) -> bool:
    """Treat every missing team/date as a gap when a registry was supplied."""
    return registry is not None and effective is None

def _apply_effective_affiliation(team: Mapping[str, Any], effective: Any, *, season: int) -> dict[str, Any]:
    return {**team, "organization_id": effective.organization_id,
            "canonical_level": canonical_level_with_affiliation(
                team, season=season, affiliation_level=effective.level_id),
            "affiliation_basis": "effective_registry"}

def _object(payload: bytes | Mapping[str, Any], label: str) -> Mapping[str, Any]:
    if isinstance(payload, bytes):
        try:
            payload = json.loads(payload)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise IncompleteMilbPayload(f"{label} is not valid JSON") from exc
    if not isinstance(payload, Mapping):
        raise IncompleteMilbPayload(f"{label} must be an object")
    return payload

def _positive_id(value: object, label: str) -> int:
    if type(value) is not int or value < 1:
        raise IncompleteMilbPayload(f"{label} lacks a positive source identifier")
    return value

def _number(value: object) -> int | None:
    return value if type(value) is int and value >= 0 else None

def _outs(value: object) -> int | None:
    if not isinstance(value, str):
        return None
    whole, dot, remainder = value.partition(".")
    if dot != "." or not whole.isdigit() or remainder not in {"0", "1", "2"}:
        return None
    return int(whole) * 3 + int(remainder)

def _name(value: object, fallback: str) -> str:
    return value.strip() if isinstance(value, str) and value.strip() else fallback

def arrival_eligibility(*, mlb_debut: date | str | None, observed_on: date,
                        assignment_kind: str | None = None) -> tuple[bool | None, str | None]:
    """Keep observed MiLB participation separate from prospect-arrival labels."""
    if assignment_kind in {"rehab", "option"}:
        return False, f"{assignment_kind}_assignment"
    if isinstance(mlb_debut, str):
        try:
            mlb_debut = date.fromisoformat(mlb_debut)
        except ValueError:
            return None, "invalid_mlb_debut_date"
    if mlb_debut is not None and mlb_debut <= observed_on:
        return False, "mlb_debut_precedes_milb_observation"
    if mlb_debut is None:
        return None, "mlb_debut_unknown_requires_followup"
    return True, None

def discover_teams(payload: bytes | Mapping[str, Any], *, season: int, sport_id: int,
                   affiliation_registry: AffiliationRegistry | None = None,
                   observed_on: date | None = None,
                   known_organization_ids: Collection[int | str] | None = None,
                   artifact: Mapping[str, Any] | None = None,
                   level_specs: Iterable[LevelSpec] | None = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    sport_levels = level_map(level_specs)
    if sport_id not in sport_levels:
        raise MilbIngestError(f"sport {sport_id} is not in the admitted MiLB set")
    doc = _object(payload, "teams")
    source_rows = doc.get("teams")
    if not isinstance(source_rows, list) or any(not isinstance(row, Mapping) for row in source_rows):
        raise IncompleteMilbPayload("teams response lacks a complete teams array")
    if doc.get("totalItems") is not None and (type(doc["totalItems"]) is not int or doc["totalItems"] != len(source_rows)):
        raise IncompleteMilbPayload("teams totalItems disagrees with teams array")
    teams, quarantine = [], []
    effective_on = observed_on or date(season, 7, 1)
    source_reference = (artifact or {}).get("metadata_path")
    known_orgs = frozenset(known_organization_ids or ())
    for index, raw in enumerate(source_rows):
        try:
            external_team = _positive_id(raw.get("id"), "team")
        except IncompleteMilbPayload:
            quarantine.append({"reason": "team_invalid_source_id", "season": season,
                "sport_id": sport_id, "source_team_id": raw.get("id"), "team_id": None,
                "organization_id": None, "level_id": sport_levels[sport_id],
                "row_index": index, "raw_artifact": source_reference})
            continue
        team_id = stable_internal_id("team", SOURCE_ID, external_team)
        source_sport = raw.get("sport") if isinstance(raw.get("sport"), Mapping) else {}
        if source_sport.get("id") not in (None, sport_id):
            raise IncompleteMilbPayload("teams response mixed a different sport")
        league = raw.get("league") if isinstance(raw.get("league"), Mapping) else {}
        parent = raw.get("parentOrg") if isinstance(raw.get("parentOrg"), Mapping) else {}
        source_parent = raw.get("parentOrgId") if type(raw.get("parentOrgId")) is int else parent.get("id")
        affiliation = affiliation_registry.at(team_id, effective_on) if affiliation_registry else None
        source_org_candidate = (stable_internal_id("org", SOURCE_ID, source_parent)
                                if type(source_parent) is int and source_parent > 0 else None)
        source_org = (source_org_candidate if source_org_candidate and
                      (source_parent in known_orgs or source_org_candidate in known_orgs) else None)
        mapped_org = affiliation.organization_id if affiliation else source_org
        venue = raw.get("venue") if isinstance(raw.get("venue"), Mapping) else {}
        level = canonical_level(sport_id=sport_id, season=season, classification=raw.get("classification"),
                                league_name=league.get("name"), team_name=raw.get("name"),
                                level_specs=level_specs)
        effective_level = _level_with_affiliation(level, affiliation.level_id if affiliation else None)
        if affiliation and source_org_candidate and source_org_candidate != affiliation.organization_id:
            # Coverage is keyed by the corroborated canonical subtype, not the
            # registry's deliberately broad Rookie umbrella.  Keep the
            # quarantine on that authenticated team/dimension so it cannot be
            # bypassed by a Complex/DSL refinement.
            quarantine.append({"reason": "affiliation_source_conflict", "season": season, "team_id": team_id,
                "organization_id": affiliation.organization_id, "level_id": effective_level,
                "mapped_organization_id": affiliation.organization_id,
                "source_organization_id": source_org_candidate, "source_parent_org_id": source_parent,
                "source_team_id": str(external_team), "raw_artifact": source_reference})
        if mapped_org is None:
            reason = "unverified_source_parent_organization" if source_parent is not None else "unresolved_affiliation"
            quarantine.append({"reason": reason, "season": season, "sport_id": sport_id,
                "source_team_id": str(external_team), "team_id": team_id, "organization_id": None,
                "level_id": effective_level, "source_parent_org_id": source_parent,
                "raw_artifact": source_reference})
        teams.append({"source_id": SOURCE_ID, "source_team_id": str(external_team), "team_id": team_id,
            "season": season, "sport_id": sport_id, "team_name": _name(raw.get("name"), str(external_team)),
            "source_classification": raw.get("classification") or source_sport.get("name"),
            "canonical_level": effective_level, "classification_era": classification_era(season),
            "league_id": stable_internal_id("league", SOURCE_ID, league["id"]) if type(league.get("id")) is int else None,
            "league_name": league.get("name"), "organization_id": mapped_org,
            "affiliation_basis": ("effective_registry" if affiliation else
                                   "verified_source_parent_org" if source_org else "unresolved_source_context"),
            "venue_id": stable_internal_id("venue", SOURCE_ID, venue["id"]) if type(venue.get("id")) is int else None})
    return sorted(teams, key=lambda row: row["team_id"]), quarantine

def schedule_games(payload: bytes | Mapping[str, Any], *, expected_start: date,
                   expected_end: date, sport_id: int) -> tuple[Mapping[str, Any], ...]:
    doc = _object(payload, "schedule")
    dates, declared = doc.get("dates"), doc.get("totalGames")
    if not isinstance(dates, list) or type(declared) is not int or declared < 0:
        raise IncompleteMilbPayload("schedule lacks dates or a valid totalGames declaration")
    rows: list[Mapping[str, Any]] = []
    for day in dates:
        if not isinstance(day, Mapping) or not isinstance(day.get("games"), list):
            raise IncompleteMilbPayload("schedule day lacks games array")
        try:
            observed_date = date.fromisoformat(day.get("date"))
        except (TypeError, ValueError) as exc:
            raise IncompleteMilbPayload("schedule day lacks a valid date") from exc
        if not expected_start <= observed_date <= expected_end:
            raise IncompleteMilbPayload("schedule returned a day outside the requested window")
        day_rows = day["games"]
        if any(not isinstance(row, Mapping) for row in day_rows):
            raise IncompleteMilbPayload("schedule game is not an object")
        if day.get("totalGames") is not None and day.get("totalGames") != len(day_rows):
            raise IncompleteMilbPayload("schedule day totalGames disagrees with games array")
        for row in day_rows:
            row_sport = row.get("sport") if isinstance(row.get("sport"), Mapping) else {}
            if row_sport.get("id") not in (None, sport_id):
                raise IncompleteMilbPayload("schedule response mixed a different sport")
        rows.extend(day_rows)
    if len(rows) != declared:
        raise IncompleteMilbPayload(f"schedule declared {declared} games but returned {len(rows)}")
    return tuple(rows)

_PLAYED_DETAILS = frozenset({"final", "completed early", "game over"})
_PENDING_DETAILS = frozenset({"postponed", "suspended"})

def _administrative_forfeit_reason(row: Mapping[str, Any]) -> str | None:
    """Recognize only the typed terminal-forfeit shape observed in StatsAPI.

    A forfeit's played score need not agree with the administrative winner, so this
    proof intentionally validates the terminal status and winner flags without
    deriving a score or winner from the on-field statistics.
    """
    status = row.get("status") if isinstance(row.get("status"), Mapping) else {}
    if {field: status.get(field) for field in (
        "abstractGameCode", "abstractGameState", "codedGameState", "detailedState", "statusCode"
    )} != {"abstractGameCode": "F", "abstractGameState": "Final", "codedGameState": "R",
           "detailedState": "Forfeit", "statusCode": "RI"}:
        return None
    reason = status.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        return None
    teams = row.get("teams") if isinstance(row.get("teams"), Mapping) else {}
    winner_flags = []
    for side in ("away", "home"):
        side_row = teams.get(side) if isinstance(teams.get(side), Mapping) else {}
        winner = side_row.get("isWinner")
        if type(winner) is not bool:
            return None
        winner_flags.append(winner)
    if sum(winner_flags) != 1:
        return None
    return reason

def _schedule_datetime(value: object, label: str) -> datetime:
    if not isinstance(value, str):
        raise IncompleteMilbPayload(f"{label} must be a source timestamp string")
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise IncompleteMilbPayload(f"{label} is not a valid source timestamp") from exc

def _schedule_identity(row: Mapping[str, Any], reference: Mapping[str, Any]) -> tuple[object, ...]:
    game_pk = _positive_id(row.get("gamePk"), "schedule game")
    season, game_type, game_guid = row.get("season"), row.get("gameType"), row.get("gameGuid")
    if (type(season) is int and not 1800 <= season <= 9999) or (
        type(season) is str and (len(season) != 4 or not season.isdecimal())) or type(season) not in (int, str):
        raise IncompleteMilbPayload(f"schedule game {game_pk} has invalid season identity")
    if not isinstance(game_type, str) or not game_type:
        raise IncompleteMilbPayload(f"schedule game {game_pk} has invalid gameType identity")
    if game_guid is not None and (not isinstance(game_guid, str) or not game_guid):
        raise IncompleteMilbPayload(f"schedule game {game_pk} has invalid gameGuid identity")
    sport = row.get("sport") if isinstance(row.get("sport"), Mapping) else {}
    scope = reference.get("request_scope")
    if not isinstance(scope, Mapping) or scope.get("kind") != "schedule":
        raise IncompleteMilbPayload(f"schedule game {game_pk} has invalid source request scope")
    scope_season = scope.get("season")
    if type(scope_season) is not int or not 1800 <= scope_season <= 9999:
        raise IncompleteMilbPayload(f"schedule game {game_pk} source scope has invalid season")
    if int(season) != scope_season:
        raise IncompleteMilbPayload(f"schedule game {game_pk} season conflicts with its source scope")
    scope_sport_id = _positive_id(scope.get("sport_id"), f"schedule game {game_pk} source sport")
    sport_id = sport.get("id", scope_sport_id)
    if type(sport_id) is not int or sport_id != scope_sport_id:
        raise IncompleteMilbPayload(f"schedule game {game_pk} sport conflicts with its source scope")
    teams = row.get("teams") if isinstance(row.get("teams"), Mapping) else {}
    team_ids = []
    for side in ("away", "home"):
        side_row = teams.get(side) if isinstance(teams.get(side), Mapping) else {}
        team = side_row.get("team") if isinstance(side_row.get("team"), Mapping) else {}
        team_ids.append(_positive_id(team.get("id"), f"schedule game {game_pk} {side} team"))
    # Include the runtime type so source string/integer identities never compare equal.
    return tuple((type(value).__name__, value) for value in
                 (game_pk, game_guid, season, game_type, sport_id, *team_ids))

def _source_ref(value: Mapping[str, Any]) -> dict[str, Any]:
    fields = ("metadata_path", "payload_sha256", "source_revision", "request_scope")
    return {field: value.get(field) for field in fields if value.get(field) is not None}

def _row_sha256(row: Mapping[str, Any]) -> str:
    return hashlib.sha256(json.dumps(row, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

def _status_evidence(row: Mapping[str, Any]) -> tuple[str, bool]:
    status = row.get("status") if isinstance(row.get("status"), Mapping) else {}
    detail = str(status.get("detailedState") or "unknown").strip()
    normalized = detail.lower()
    source_codes = (status.get("statusCode"), status.get("codedGameState"), status.get("abstractGameCode"))
    played_terminal = ((normalized in _PLAYED_DETAILS and any(code in {"F", "O"} for code in source_codes))
                       or _administrative_forfeit_reason(row) is not None)
    return detail, played_terminal

def _lifecycle_value(row: Mapping[str, Any], field: str) -> object:
    """Treat only an exact, typed reference to this row's timestamp as a no-op."""
    value = row.get(field)
    if value is not None and value == row.get("gameDate"):
        _schedule_datetime(value, "schedule lifecycle self-reference")
        return None
    return value

def _link_kind(earlier: Mapping[str, Any], later: Mapping[str, Any]) -> str | None:
    earlier_date, later_date = earlier.get("gameDate"), later.get("gameDate")
    matches = []
    for kind, outbound, inbound in (
        ("reschedule", "rescheduleDate", "rescheduledFrom"),
        ("resume", "resumeDate", "resumedFrom"),
    ):
        if (_lifecycle_value(earlier, outbound) == later_date and
                _lifecycle_value(later, inbound) == earlier_date):
            matches.append(kind)
    if len(matches) > 1:
        raise IncompleteMilbPayload(f"schedule lifecycle has ambiguous links at {earlier_date}")
    return matches[0] if matches else None

def _final_state_alias(row: Mapping[str, Any]) -> tuple[tuple[Any, ...], dict[str, Any]] | None:
    """Return the invariant final-result projection for an effective non-lifecycle alias.

    StatsAPI can publish one completed game under two scheduled-calendar rows.  This
    is deliberately narrower than lifecycle resolution: it accepts only Final rows
    with no effective lifecycle fields beyond exact self-references, and only when
    all identity and final-result fields carried by the schedule agree.  Schedule
    timing remains source evidence rather than becoming an arbitrary selected value.
    """
    if any(_lifecycle_value(row, field) is not None for field in
           ("rescheduleDate", "rescheduledFrom", "resumeDate", "resumedFrom")):
        return None
    game_guid = row.get("gameGuid")
    if not isinstance(game_guid, str) or not game_guid.strip():
        return None
    status = row.get("status") if isinstance(row.get("status"), Mapping) else {}
    status_fields = ("abstractGameCode", "abstractGameState", "codedGameState", "detailedState", "statusCode")
    canonical_status = {field: status.get(field) for field in status_fields}
    if canonical_status != {"abstractGameCode": "F", "abstractGameState": "Final",
                            "codedGameState": "F", "detailedState": "Final", "statusCode": "F"}:
        return None
    official_date = row.get("officialDate")
    if not isinstance(official_date, str):
        return None
    try:
        date.fromisoformat(official_date)
    except ValueError:
        return None
    teams = row.get("teams") if isinstance(row.get("teams"), Mapping) else {}
    canonical_teams: dict[str, dict[str, Any]] = {}
    for side in ("away", "home"):
        value = teams.get(side) if isinstance(teams.get(side), Mapping) else {}
        team = value.get("team") if isinstance(value.get("team"), Mapping) else {}
        team_id = team.get("id")
        score, is_winner = value.get("score"), value.get("isWinner")
        if (type(team_id) is not int or team_id < 1 or type(score) is not int or score < 0 or
                type(is_winner) is not bool):
            return None
        canonical_teams[side] = {"team": {"id": team_id}, "score": score, "isWinner": is_winner}
    is_tie, scheduled_innings, tiebreaker = row.get("isTie"), row.get("scheduledInnings"), row.get("tiebreaker")
    if type(is_tie) is not bool or type(scheduled_innings) is not int or scheduled_innings < 1 or tiebreaker not in {"Y", "N"}:
        return None
    away, home = canonical_teams["away"], canonical_teams["home"]
    if away["score"] == home["score"]:
        if not is_tie or away["isWinner"] or home["isWinner"]:
            return None
    elif (is_tie or away["isWinner"] is not (away["score"] > home["score"]) or
          home["isWinner"] is not (home["score"] > away["score"])):
        return None
    projection = {"gamePk": row.get("gamePk"), "gameGuid": row.get("gameGuid"), "season": row.get("season"),
                  "gameType": row.get("gameType"), "officialDate": official_date,
                  "status": canonical_status, "teams": canonical_teams,
                  "isTie": is_tie, "scheduledInnings": scheduled_innings, "tiebreaker": tiebreaker}
    sport = row.get("sport") if isinstance(row.get("sport"), Mapping) else {}
    if sport:
        sport_id = sport.get("id")
        if type(sport_id) is not int or sport_id < 1:
            return None
        projection["sport"] = {"id": sport_id}
    signature = json.dumps(projection, sort_keys=True, separators=(",", ":"))
    return (signature,), projection

def _coalesced_final_alias(nodes: list[tuple[str, tuple[Mapping[str, Any], list[Mapping[str, Any]]]]]) -> dict[str, Any] | None:
    """Construct a timing-free schedule projection when every raw row is equivalent."""
    aliases = [_final_state_alias(row) for _digest, (row, _refs) in nodes]
    if not aliases or any(alias is None for alias in aliases):
        return None
    signatures = {alias[0] for alias in aliases if alias is not None}
    if len(signatures) != 1:
        return None
    # The projection contains no scheduled timestamp or other variant-specific
    # calendar metadata, so it is not a timestamp- or sort-selected raw row.
    return aliases[0][1] if aliases[0] is not None else None

def resolve_schedule_lifecycles(
    variants: Iterable[tuple[Mapping[str, Any], Mapping[str, Any]]], *,
    requested_end: date, outcome_cutoff: date,
) -> ScheduleResolution:
    """Select one source-linked lifecycle row per game without fitting outcomes."""
    grouped: dict[int, list[tuple[Mapping[str, Any], Mapping[str, Any]]]] = {}
    for row, reference in variants:
        if not isinstance(row, Mapping) or not isinstance(reference, Mapping):
            raise IncompleteMilbPayload("schedule lifecycle variants require row and source-reference objects")
        pk = _positive_id(row.get("gamePk"), "schedule game")
        grouped.setdefault(pk, []).append((row, reference))

    selected: list[ScheduleSelection] = []
    evidence: list[dict[str, Any]] = []
    pending: list[dict[str, Any]] = []
    for game_pk in sorted(grouped):
        rows_with_refs = grouped[game_pk]
        identities = {_schedule_identity(row, reference) for row, reference in rows_with_refs}
        if len(identities) != 1:
            raise IncompleteMilbPayload(f"schedule game {game_pk} has conflicting typed identity")
        unique: dict[str, tuple[Mapping[str, Any], list[Mapping[str, Any]]]] = {}
        for row, reference in rows_with_refs:
            digest = _row_sha256(row)
            existing = unique.get(digest)
            if existing is not None and existing[0] != row:
                raise IncompleteMilbPayload(f"schedule game {game_pk} has a row hash collision")
            if existing is None:
                unique[digest] = (row, [])
            unique[digest][1].append(_source_ref(reference))
        nodes = sorted(unique.items(), key=lambda item: (str(item[1][0].get("gameDate")), item[0]))
        if len(nodes) > 1:
            for _digest, (row, _refs) in nodes:
                _schedule_datetime(row.get("gameDate"), f"schedule game {game_pk} gameDate")

        edges: list[tuple[int, int, str]] = []
        for left in range(len(nodes)):
            for right in range(len(nodes)):
                if left == right:
                    continue
                earlier, later = nodes[left][1][0], nodes[right][1][0]
                kind = _link_kind(earlier, later)
                if kind is not None:
                    if _schedule_datetime(earlier.get("gameDate"), "lifecycle origin") >= _schedule_datetime(later.get("gameDate"), "lifecycle successor"):
                        raise IncompleteMilbPayload(f"schedule game {game_pk} lifecycle link is not chronological")
                    edges.append((left, right, kind))
        indegree = [0] * len(nodes); outdegree = [0] * len(nodes)
        for left, right, _kind in edges:
            outdegree[left] += 1; indegree[right] += 1
        alias_game = _coalesced_final_alias(nodes) if len(nodes) > 1 and not edges else None
        if alias_game is None and len(nodes) > 1 and (len(edges) != len(nodes) - 1 or max(indegree) > 1 or max(outdegree) > 1 or
                                                       sum(value == 0 for value in indegree) != 1 or sum(value == 0 for value in outdegree) != 1):
            raise IncompleteMilbPayload(f"schedule game {game_pk} has unlinked, branched, or cyclic lifecycle variants")
        tail_index = outdegree.index(0)
        tail_digest, (tail, _tail_refs) = nodes[tail_index]
        all_refs = sorted(
            {json.dumps(ref, sort_keys=True, separators=(",", ":")): ref
             for _digest, (_row, refs) in nodes for ref in refs}.values(),
            key=lambda ref: json.dumps(ref, sort_keys=True, separators=(",", ":")),
        )
        selected_game = alias_game if alias_game is not None else tail
        selected.append(ScheduleSelection(selected_game, tuple(all_refs)))
        detail, _played = _status_evidence(selected_game)
        normalized_detail = detail.lower()
        outbound = tail.get("rescheduleDate") if normalized_detail == "postponed" else tail.get("resumeDate")
        pending_row = None
        if normalized_detail in _PENDING_DETAILS and outbound is not None:
            expected = _schedule_datetime(outbound, f"schedule game {game_pk} expected successor")
            expected_date = expected.date()
            if expected_date <= requested_end:
                raise IncompleteMilbPayload(f"schedule game {game_pk} lacks its in-window lifecycle successor")
            if expected_date <= outcome_cutoff:
                pending_row = {"game_pk": game_pk,
                    "reason": "lifecycle_successor_outside_requested_window",
                    "expected_successor_at": outbound, "source_refs": all_refs}
                pending.append(pending_row)
        if len(nodes) > 1 or pending_row is not None:
            evidence.append({
                "game_pk": game_pk,
                "resolution_kind": "final_state_alias" if alias_game is not None else "linked_lifecycle",
                "selected_row_sha256": None if alias_game is not None else tail_digest,
                "alias_row_sha256s": [digest for digest, _node in nodes] if alias_game is not None else [],
                "pending_reason": pending_row["reason"] if pending_row else None,
                "variants": [
                    {"row_sha256": digest, "game_date": row.get("gameDate"),
                     "official_date": row.get("officialDate"), "status": _status_evidence(row)[0],
                     "played_terminal": _status_evidence(row)[1], "source_refs": sorted(
                         refs, key=lambda ref: json.dumps(ref, sort_keys=True, separators=(",", ":")))}
                    for digest, (row, refs) in nodes
                ],
                "links": [{"from_row_sha256": nodes[left][0], "to_row_sha256": nodes[right][0], "kind": kind}
                          for left, right, kind in sorted(edges)],
            })
    return ScheduleResolution(tuple(selected), tuple(evidence), tuple(pending))

def normalize_roster(payload: bytes | Mapping[str, Any], *, team: Mapping[str, Any],
                     season: int, artifact: Mapping[str, Any],
                     observed_on: date | None = None,
                     affiliation_registry: AffiliationRegistry | None = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    entries = _object(payload, "roster").get("roster")
    if not isinstance(entries, list) or any(not isinstance(row, Mapping) for row in entries):
        raise IncompleteMilbPayload("roster response lacks a roster array")
    participants, quarantine = [], []
    observation_date = observed_on or date(season, 7, 1)
    effective = affiliation_registry.at(str(team["team_id"]), observation_date) if affiliation_registry else None
    if _has_dated_affiliation_gap(team, affiliation_registry, effective):
        return [], [{"reason": "missing_dated_affiliation", "season": season,
            "team_id": team["team_id"], "source_team_id": team.get("source_team_id"),
            "organization_id": None, "level_id": None,
            "observation_date": observation_date.isoformat(),
            "raw_artifact": artifact.get("metadata_path")}]
    if effective:
        team = _apply_effective_affiliation(team, effective, season=season)
    for index, entry in enumerate(entries):
        person = entry.get("person") if isinstance(entry.get("person"), Mapping) else {}
        external_id = person.get("id")
        if type(external_id) is not int or external_id < 1:
            quarantine.append({"reason": "roster_person_invalid_source_id", "season": season,
                "source_person_id": external_id, "team_id": team["team_id"],
                "source_team_id": team.get("source_team_id"), "organization_id": team.get("organization_id"),
                "level_id": team.get("canonical_level"), "row_index": index,
                "raw_artifact": artifact.get("metadata_path")})
            continue
        position = entry.get("position") if isinstance(entry.get("position"), Mapping) else {}
        status = entry.get("status") if isinstance(entry.get("status"), Mapping) else {}
        roster_status = status.get("description") or status.get("code")
        status_text = str(roster_status or "").lower()
        assignment_kind = ("rehab" if "rehab" in status_text else
                           "option" if "option" in status_text else None)
        eligible, exclusion = arrival_eligibility(
            mlb_debut=person.get("mlbDebutDate"), observed_on=observation_date,
            assignment_kind=assignment_kind,
        )
        participants.append({"person_id": stable_internal_id("person", SOURCE_ID, external_id),
            "source_person_id": str(external_id), "display_name": _name(person.get("fullName"), str(external_id)),
            "team_id": team["team_id"], "organization_id": team.get("organization_id"), "season": season,
            "level_id": team["canonical_level"], "population_source": "full_season_roster",
            "roster_status": roster_status, "position_code": position.get("code"),
            "mlb_debut": person.get("mlbDebutDate"), "prospect_arrival_eligible": eligible,
            "arrival_exclusion_reason": exclusion,
            "observation_date": observation_date.isoformat(),
            "raw_artifact": artifact.get("metadata_path")})
    return participants, quarantine

_BATTING_FIELDS = {"plate_appearances": "plateAppearances", "at_bats": "atBats", "runs": "runs",
    "hits": "hits", "doubles": "doubles", "triples": "triples", "home_runs": "homeRuns", "rbi": "rbi",
    "base_on_balls": "baseOnBalls", "strike_outs": "strikeOuts", "stolen_bases": "stolenBases",
    "caught_stealing": "caughtStealing", "sac_flies": "sacFlies", "sac_bunts": "sacBunts", "total_bases": "totalBases"}
_PITCHING_FIELDS = {"batters_faced": "battersFaced", "hits": "hits", "runs": "runs",
    "earned_runs": "earnedRuns", "base_on_balls": "baseOnBalls", "strike_outs": "strikeOuts", "home_runs": "homeRuns"}

_NO_PLAY_TEAM_CARRYOVER_RATES = {
    "batting": frozenset({"avg", "obp", "ops", "slg"}),
    "pitching": frozenset({"era", "whip"}),
}
_NO_PLAY_PLAYER_ZERO_SUMMARIES = {
    "batting": "0-0",
    "pitching": "0.0 IP, 0 ER, 0 K, 0 BB",
}

def _is_no_play_shell_stat(
    source_scope: str, stat_group: str, field: str, value: Any,
) -> bool:
    """Recognize empty values and authenticated historical shell markers.

    Exceptions are scoped to their authenticated location, not general licenses
    to ignore participation counters, rate-like field names, or summary text.
    Decimal avoids truncating fractional counters or underflowing numeric strings
    into a false zero. Unsupported and nonfinite values must fail closed.
    """
    if value is None:
        return True
    if isinstance(value, str):
        # Game 752417 is a cancelled, otherwise zero/statless boxscore whose
        # two team pitching WHIP values are the literal no-stat marker "-".
        # Keep this untrimmed and location-specific: a dash in a counter,
        # player line, unknown field, or summary remains contradictory source
        # evidence and must reach the no-play quarantine path.
        if (source_scope == "team" and stat_group == "pitching"
                and field == "whip" and value == "-"):
            return True
        value = value.strip()
        if value in {"", ".---", "-.--"}:
            return True
        if (source_scope == "player" and field == "summary"
                and value == _NO_PLAY_PLAYER_ZERO_SUMMARIES[stat_group]):
            return True
    if type(value) not in (int, float, str):
        return False
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return False
    if not number.is_finite():
        return False
    if number == 0:
        return True
    if (source_scope == "team" and field in _NO_PLAY_TEAM_CARRYOVER_RATES[stat_group]
            and number > 0):
        return True
    return (source_scope == "player" and stat_group == "batting"
            and field == "gamesPlayed" and type(value) is int and value == 1)


def _no_play_container_conflict(
    *, side: str | None, source_scope: str, source_person_id: object,
    source_field: str, source_value: Any, stat_group: str | None = None,
) -> dict[str, Any]:
    """Record a malformed game-stat boundary without traversing its contents."""
    return {
        "side": side,
        "source_scope": source_scope,
        "source_person_id": source_person_id,
        "stat_group": stat_group,
        "source_field": source_field,
        "source_value": source_value,
    }

def _no_play_performance_conflicts(box_teams: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Locate contradictory or unsupported game stats before suppressing shells.

    Inspect all batting/pitching fields, including fields not currently exported.
    A present malformed enclosing container is itself unsupported evidence: record
    its boundary but never recursively inspect embedded values.  seasonStats,
    fielding, and unrelated team/player metadata remain out of scope.
    Contradictions deny completeness; they do not establish a played result.
    """
    conflicts = []
    for side in ("away", "home"):
        if side not in box_teams:
            continue
        team_box = box_teams[side]
        if not isinstance(team_box, Mapping):
            conflicts.append(_no_play_container_conflict(
                side=side, source_scope="team", source_person_id=None,
                source_field="side_box", source_value=team_box,
            ))
            continue

        sources: list[tuple[str, object, Mapping[str, Any]]] = []
        if "teamStats" in team_box:
            team_stats = team_box["teamStats"]
            if not isinstance(team_stats, Mapping):
                conflicts.append(_no_play_container_conflict(
                    side=side, source_scope="team", source_person_id=None,
                    source_field="teamStats", source_value=team_stats,
                ))
            else:
                sources.append(("team", None, team_stats))

        if "players" in team_box:
            players = team_box["players"]
            if not isinstance(players, Mapping):
                conflicts.append(_no_play_container_conflict(
                    side=side, source_scope="team", source_person_id=None,
                    source_field="players", source_value=players,
                ))
            else:
                for player_key in sorted(players, key=str):
                    player = players[player_key]
                    if not isinstance(player, Mapping):
                        conflicts.append(_no_play_container_conflict(
                            side=side, source_scope="player",
                            source_person_id=player_key, source_field="player",
                            source_value=player,
                        ))
                        continue
                    person = player.get("person") if isinstance(player.get("person"), Mapping) else {}
                    source_person_id = person.get("id", player_key)
                    if "stats" not in player:
                        continue
                    stats = player["stats"]
                    if not isinstance(stats, Mapping):
                        conflicts.append(_no_play_container_conflict(
                            side=side, source_scope="player",
                            source_person_id=source_person_id, source_field="stats",
                            source_value=stats,
                        ))
                        continue
                    sources.append(("player", source_person_id, stats))
        for source_scope, source_person_id, stats in sources:
            for stat_group in ("batting", "pitching"):
                if stat_group not in stats:
                    continue
                line = stats[stat_group]
                if not isinstance(line, Mapping):
                    conflicts.append(_no_play_container_conflict(
                        side=side, source_scope=source_scope,
                        source_person_id=source_person_id,
                        stat_group=stat_group, source_field=stat_group,
                        source_value=line,
                    ))
                    continue
                for field, value in line.items():
                    if not _is_no_play_shell_stat(
                            source_scope, stat_group, field, value):
                        conflicts.append({
                            "side": side, "source_scope": source_scope,
                            "source_person_id": source_person_id,
                            "stat_group": stat_group, "source_field": field,
                            "source_value": value,
                        })
    return conflicts

def normalize_game(schedule: Mapping[str, Any], boxscore: bytes | Mapping[str, Any], *,
                   team_index: Mapping[str, Mapping[str, Any]], artifact: Mapping[str, Any],
                   affiliation_registry: AffiliationRegistry | None = None) -> dict[str, list[dict[str, Any]]]:
    game_pk = _positive_id(schedule.get("gamePk"), "game")
    box = _object(boxscore, "boxscore")
    source_teams = schedule.get("teams") if isinstance(schedule.get("teams"), Mapping) else {}
    status = schedule.get("status") if isinstance(schedule.get("status"), Mapping) else {}
    detail, abstract = str(status.get("detailedState") or "unknown"), str(status.get("abstractGameState") or "").lower()
    normalized_status = detail.strip().lower()
    is_no_play = any(token in normalized_status for token in ("cancel", "postpon"))
    source_box_teams = box.get("teams")
    if is_no_play and "teams" in box and not isinstance(source_box_teams, Mapping):
        # A present root teams container is not an optional empty shell. Keep
        # its raw value as conflict evidence before the normal path coerces it
        # to an empty mapping, and do not recurse into malformed contents.
        no_play_conflicts = [_no_play_container_conflict(
            side=None, source_scope="boxscore", source_person_id=None,
            source_field="teams", source_value=source_box_teams,
        )]
    elif is_no_play:
        no_play_conflicts = _no_play_performance_conflicts(
            source_box_teams if isinstance(source_box_teams, Mapping) else {})
    else:
        no_play_conflicts = []
    box_teams = source_box_teams if isinstance(source_box_teams, Mapping) else {}
    terminal_details = {"final", "completed early", "game over"}
    administrative_forfeit_reason = _administrative_forfeit_reason(schedule)
    is_administrative_forfeit = administrative_forfeit_reason is not None
    is_complete = ((normalized_status in terminal_details and not is_no_play)
                   or is_administrative_forfeit)
    try:
        observed_on = date.fromisoformat(str(schedule.get("officialDate")))
    except ValueError as exc:
        raise IncompleteMilbPayload("game lacks a valid officialDate") from exc
    game_id = f"game:{SOURCE_ID}:{game_pk}"
    result = {name: [] for name in ("game", "team_game", "player_game_batting", "player_game_pitching", "population", "quarantine")}
    team_context = {}
    game_team_ids = {}
    for side in ("away", "home"):
        side_value = source_teams.get(side) if isinstance(source_teams.get(side), Mapping) else {}
        external = side_value.get("team", {}).get("id") if isinstance(side_value.get("team"), Mapping) else None
        external_id = _positive_id(external, f"{side} team")
        team = team_index.get(str(external_id))
        if team is None:
            raise IncompleteMilbPayload(f"game {game_pk} references undiscovered team {external_id}")
        game_team_ids[side] = team["team_id"]
        effective = affiliation_registry.at(team["team_id"], observed_on) if affiliation_registry else None
        if _has_dated_affiliation_gap(team, affiliation_registry, effective):
            # Do not let discovery identity stand in for a missing dated
            # membership. The affected side remains only in the schedule
            # denominator; an independently authenticated opponent may still
            # retain its own result rows.
            result["quarantine"].append({"reason": "missing_dated_affiliation", "game_id": game_id,
                "season": int(schedule.get("season")), "team_id": team["team_id"],
                "source_team_id": team.get("source_team_id"), "organization_id": None,
                "level_id": None, "official_date": observed_on.isoformat(),
                "raw_artifact": artifact.get("metadata_path")})
            continue
        if effective:
            team = _apply_effective_affiliation(team, effective, season=int(schedule.get("season")))
        team_context[side] = (team["team_id"], team)
    if not team_context:
        return result
    result["game"].append({"source_id": SOURCE_ID, "source_game_id": str(game_pk), "game_id": game_id,
        "season": int(schedule.get("season")), "official_date": schedule.get("officialDate"), "game_type": schedule.get("gameType"),
        "source_status": detail, "completion_status": "not_played" if is_no_play else "terminal_final" if is_complete else "partial",
        "performance_status": ("conflicting_source_evidence" if no_play_conflicts else
                               "not_played" if is_no_play else
                               "completed_on_field" if is_complete else "partial"),
        "official_result_basis": "administrative_forfeit" if is_administrative_forfeit else "on_field" if is_complete else None,
        "official_result_reason": administrative_forfeit_reason,
        "is_complete": is_complete, "is_partial": not is_complete and not is_no_play, "is_no_play": is_no_play,
        "away_team_id": game_team_ids["away"], "home_team_id": game_team_ids["home"],
        "raw_artifact": artifact.get("metadata_path")})
    if no_play_conflicts:
        # Keep the schedule classification and immutable box binding, but admit
        # no team/player performance from contradictory source evidence.  A
        # quarantine on both game sides prevents either coverage cell from
        # becoming complete while the raw conflict awaits resolution.
        for team_id, team in team_context.values():
            result["quarantine"].append({
                "reason": "contradictory_no_play_performance", "game_id": game_id,
                "season": int(schedule.get("season")), "source_status": detail,
                "team_id": team_id, "source_team_id": team.get("source_team_id"),
                "organization_id": team.get("organization_id"),
                "level_id": team["canonical_level"],
                "conflicting_primitives": no_play_conflicts,
                "raw_artifact": artifact.get("metadata_path"),
            })
        return result
    if not is_no_play and not all(isinstance(box_teams.get(side), Mapping) for side in ("away", "home")):
        raise IncompleteMilbPayload("played game lacks both boxscore team objects")
    for side, (team_id, team) in team_context.items():
        team_box = box_teams.get(side) if isinstance(box_teams.get(side), Mapping) else {}
        if is_administrative_forfeit:
            schedule_side = source_teams.get(side) if isinstance(source_teams.get(side), Mapping) else {}
            schedule_team = schedule_side.get("team") if isinstance(schedule_side.get("team"), Mapping) else {}
            schedule_team_id = _positive_id(schedule_team.get("id"), f"schedule {side} team")
            box_team = team_box.get("team") if isinstance(team_box.get("team"), Mapping) else {}
            box_team_id = _positive_id(box_team.get("id"), f"boxscore {side} team")
            if box_team_id != schedule_team_id:
                raise IncompleteMilbPayload(
                    f"administrative forfeit boxscore {side} team {box_team_id} conflicts with schedule {schedule_team_id}"
                )
        batting = team_box.get("teamStats", {}).get("batting", {}) if isinstance(team_box.get("teamStats"), Mapping) else {}
        mandatory_batting = ("atBats", "hits", "homeRuns", "baseOnBalls", "strikeOuts", "sacFlies", "totalBases")
        if is_complete and any(_number(batting.get(field)) is None for field in mandatory_batting):
            raise IncompleteMilbPayload(f"completed game lacks mandatory {side} team batting counts")
        result["team_game"].append({"game_id": game_id, "team_id": team_id,
            "organization_id": team.get("organization_id"), "season": int(schedule.get("season")),
            "level_id": team["canonical_level"], "side": side, "outcome_complete": is_complete,
            **{name: _number(batting.get(source)) for name, source in _BATTING_FIELDS.items()},
            "team_pitching_earned_runs": _number(
                (team_box.get("teamStats", {}).get("pitching", {})
                 if isinstance(team_box.get("teamStats"), Mapping) else {}).get("earnedRuns")
            ),
            "raw_artifact": artifact.get("metadata_path")})
        if is_no_play:
            # Lineup/player shells in a cancelled or postponed boxscore do not
            # establish either performance observations or game participation.
            continue
        players = team_box.get("players")
        if not isinstance(players, Mapping) or (is_complete and not players):
            if is_complete:
                raise IncompleteMilbPayload("completed game lacks player boxscore mapping")
            continue
        for player in players.values():
            if not isinstance(player, Mapping):
                continue
            person = player.get("person") if isinstance(player.get("person"), Mapping) else {}
            external_person = person.get("id")
            if type(external_person) is not int or external_person < 1:
                result["quarantine"].append({"reason": "result_person_invalid_source_id", "game_id": game_id,
                    "season": int(schedule.get("season")), "source_person_id": external_person,
                    "team_id": team_id, "source_team_id": team.get("source_team_id"),
                    "organization_id": team.get("organization_id"), "level_id": team["canonical_level"],
                    "raw_artifact": artifact.get("metadata_path")})
                continue
            person_id, stats, observed = stable_internal_id("person", SOURCE_ID, external_person), player.get("stats"), False
            stats = stats if isinstance(stats, Mapping) else {}
            if isinstance(stats.get("batting"), Mapping) and stats["batting"]:
                line = stats["batting"]
                if is_complete and any(_number(line.get(field)) is None for field in mandatory_batting):
                    raise IncompleteMilbPayload("completed game lacks mandatory player batting counts")
                result["player_game_batting"].append({"game_id": game_id, "person_id": person_id, "team_id": team_id,
                    "organization_id": team.get("organization_id"), "season": int(schedule.get("season")),
                    "level_id": team["canonical_level"], "outcome_complete": is_complete,
                    **{name: _number(line.get(source)) for name, source in _BATTING_FIELDS.items()},
                    "raw_artifact": artifact.get("metadata_path")})
                observed = True
            if isinstance(stats.get("pitching"), Mapping) and stats["pitching"]:
                line = stats["pitching"]
                if is_complete and (_outs(line.get("inningsPitched")) is None or _number(line.get("battersFaced")) is None):
                    raise IncompleteMilbPayload("completed game lacks mandatory player pitching workload")
                result["player_game_pitching"].append({"game_id": game_id, "person_id": person_id, "team_id": team_id,
                    "organization_id": team.get("organization_id"), "season": int(schedule.get("season")),
                    "level_id": team["canonical_level"], "outcome_complete": is_complete, "outs": _outs(line.get("inningsPitched")),
                    **{name: _number(line.get(source)) for name, source in _PITCHING_FIELDS.items()},
                    "raw_artifact": artifact.get("metadata_path")})
                observed = True
            result["population"].append({"person_id": person_id, "source_person_id": str(external_person),
                "display_name": _name(person.get("fullName"), str(external_person)), "team_id": team_id,
                "organization_id": team.get("organization_id"), "season": int(schedule.get("season")),
                "level_id": team["canonical_level"], "population_source": "game_result",
                "has_primitive_result": observed, "observation_date": observed_on.isoformat(),
                "raw_artifact": artifact.get("metadata_path")})
        if is_complete:
            side_batting = [row for row in result["player_game_batting"] if row["team_id"] == team_id]
            if not side_batting:
                raise IncompleteMilbPayload(f"completed game has no {side} player batting lines")
            for target, source in _BATTING_FIELDS.items():
                expected = _number(batting.get(source))
                if expected is None:
                    continue
                observed_values = [row.get(target) for row in side_batting]
                if any(value is None for value in observed_values) or sum(observed_values) != expected:
                    raise IncompleteMilbPayload(
                        f"completed game unreconciled {side} batting {source}: team={expected}, players={observed_values}"
                    )
            team_pitching = (team_box.get("teamStats", {}).get("pitching", {})
                             if isinstance(team_box.get("teamStats"), Mapping) else {})
            side_pitching = [row for row in result["player_game_pitching"] if row["team_id"] == team_id]
            if _outs(team_pitching.get("inningsPitched")) is None or _number(team_pitching.get("battersFaced")) is None:
                raise IncompleteMilbPayload(f"completed game lacks mandatory {side} team pitching workload")
            if not side_pitching:
                raise IncompleteMilbPayload(f"completed game has no {side} player pitching lines")
            pitching_expected = {"outs": _outs(team_pitching.get("inningsPitched")),
                **{name: _number(team_pitching.get(source)) for name, source in _PITCHING_FIELDS.items()}}
            for target, expected in pitching_expected.items():
                # Official Baseball Rule 9.16(i) permits individual pitcher ER
                # to differ from the club total after fielding-error reconstruction.
                if target == "earned_runs":
                    continue
                if expected is None:
                    continue
                observed_values = [row.get(target) for row in side_pitching]
                if not observed_values or any(value is None for value in observed_values) or sum(observed_values) != expected:
                    raise IncompleteMilbPayload(
                        f"completed game unreconciled {side} pitching {target}: team={expected}, players={observed_values}"
                    )
    return result

def aggregate_player_seasons(rows: Iterable[Mapping[str, Any]], *, kind: str) -> list[dict[str, Any]]:
    if kind not in {"batting", "pitching"}:
        raise MilbIngestError("aggregate kind must be batting or pitching")
    fields = tuple(_BATTING_FIELDS) if kind == "batting" else ("outs", *_PITCHING_FIELDS)
    grouped = {}
    for row in rows:
        key = (row["person_id"], row["team_id"], row.get("organization_id"), row["season"], row["level_id"])
        aggregate = grouped.setdefault(key, {"person_id": key[0], "team_id": key[1], "organization_id": key[2],
            "season": key[3], "level_id": key[4], "observed_game_count": 0, "complete_game_count": 0,
            "observed_games_complete": True, "outcome_complete": True, **{field: 0 for field in fields}})
        aggregate["observed_game_count"] += 1
        aggregate["complete_game_count"] += int(row.get("outcome_complete") is True)
        aggregate["observed_games_complete"] = (aggregate["observed_games_complete"] and
                                                  row.get("outcome_complete") is True)
        aggregate["outcome_complete"] = aggregate["observed_games_complete"]
        for field in fields:
            value = row.get(field)
            if value is None:
                aggregate[field] = None
            elif aggregate[field] is not None:
                aggregate[field] += value
    order = lambda item: tuple("" if value is None else str(value) for value in item)
    return [grouped[key] for key in sorted(grouped, key=order)]

def union_population(*collections: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    grouped = {}
    for collection in collections:
        for row in collection:
            key = (str(row["person_id"]), str(row["team_id"]), int(row["season"]))
            current = grouped.setdefault(key, {**row, "population_sources": [], "source_lineages": [],
                "status_evidence": [], "eligibility_evidence": [], "observations": []})
            source = row.get("population_source")
            if source and source not in current["population_sources"]:
                current["population_sources"].append(source)
            lineage = row.get("raw_artifact")
            if lineage and lineage not in current["source_lineages"]:
                current["source_lineages"].append(lineage)
            evidence = {name: row.get(name) for name in ("population_source", "organization_id", "level_id",
                "observation_date", "roster_status", "mlb_debut",
                "prospect_arrival_eligible", "arrival_exclusion_reason", "raw_artifact")}
            current["observations"].append(evidence)
            if row.get("roster_status") is not None and evidence not in current["status_evidence"]:
                current["status_evidence"].append(evidence)
            eligibility = row.get("prospect_arrival_eligible")
            if eligibility is not None and evidence not in current["eligibility_evidence"]:
                current["eligibility_evidence"].append(evidence)
    for row in grouped.values():
        row["population_sources"].sort()
        row["source_lineages"].sort()
        row["raw_artifact"] = row["source_lineages"][0] if len(row["source_lineages"]) == 1 else None
        eligibility_values = {evidence["prospect_arrival_eligible"] for evidence in row["eligibility_evidence"]}
        row["prospect_arrival_eligible"] = next(iter(eligibility_values)) if len(eligibility_values) == 1 else None
        if len(eligibility_values) > 1:
            row["arrival_exclusion_reason"] = "conflicting_eligibility_evidence"
        statuses = {evidence["roster_status"] for evidence in row["status_evidence"]}
        row["roster_status"] = next(iter(statuses)) if len(statuses) == 1 else None
        if len(statuses) > 1:
            row["roster_status_conflict"] = True
        debuts = {evidence["mlb_debut"] for evidence in row["observations"] if evidence["mlb_debut"] is not None}
        row["mlb_debut"] = next(iter(debuts)) if len(debuts) == 1 else None
        if len(debuts) > 1:
            row["mlb_debut_conflict"] = True
        organizations = {evidence["organization_id"] for evidence in row["observations"]
                         if evidence["organization_id"] is not None}
        levels = {evidence["level_id"] for evidence in row["observations"] if evidence["level_id"] is not None}
        row["organization_id"] = next(iter(organizations)) if len(organizations) == 1 else None
        row["level_id"] = next(iter(levels)) if len(levels) == 1 else None
        if len(organizations) > 1 or len(levels) > 1:
            row["affiliation_evidence_conflict"] = True
        row.pop("population_source", None)
    return [grouped[key] for key in sorted(grouped)]

class StatsApiMilbClient:
    """Policy-constrained client with exact-URL replay and explicit refresh."""
    def __init__(self, transport: PolicyTransport, *, refresh: bool = False):
        self.transport, self.refresh, self._latest_by_url = transport, refresh, {}
        raw_root = transport.store.root / "raw" / SOURCE_ID
        if raw_root.is_dir():
            for path in raw_root.rglob("*.json"):
                try:
                    artifact = transport.store.load(path.relative_to(transport.store.root))
                except Exception:
                    continue
                prior = self._latest_by_url.get(artifact.request_url)
                if prior is None or artifact.retrieved_at > prior.retrieved_at:
                    self._latest_by_url[artifact.request_url] = artifact
    @classmethod
    def create(cls, *, root: Path, source_registry: Path, offline: bool = False, refresh: bool = False):
        if offline and refresh:
            raise MilbIngestError("offline refresh requires online mode")
        return cls(PolicyTransport(SourcePolicies.from_file(source_registry), ImmutableRawStore(root), offline=offline), refresh=refresh)
    def _fetch(self, endpoint: str, url: str):
        cached = self._latest_by_url.get(url)
        result = self.transport.fetch(SOURCE_ID, endpoint, url,
            cache_metadata=None if self.refresh or cached is None else cached.metadata_path)
        self._latest_by_url[url] = result.artifact
        return result
    def teams(self, *, sport_id: int, season: int):
        query = urlencode({"sportId": sport_id, "season": season, "hydrate": "league,venue,parentOrg"})
        return self._fetch(TEAM_ENDPOINT, f"https://statsapi.mlb.com/api/v1/teams?{query}")
    def schedule(self, *, sport_id: int, start: date, end: date):
        query = urlencode({"sportId": sport_id, "startDate": start.isoformat(), "endDate": end.isoformat(), "gameType": "R,F,D,L,W"})
        return self._fetch(SCHEDULE_ENDPOINT, f"https://statsapi.mlb.com/api/v1/schedule?{query}")
    def roster(self, *, team_id: int, season: int):
        query = urlencode({"rosterType": "fullSeason", "season": season, "hydrate": "person(currentTeam,rosterEntries)"})
        return self._fetch(ROSTER_ENDPOINT, f"https://statsapi.mlb.com/api/v1/teams/{team_id}/roster?{query}")
    def boxscore(self, game_pk: int):
        return self._fetch(GAME_ENDPOINT, f"https://statsapi.mlb.com/api/v1/game/{game_pk}/boxscore")

def artifact_dict(result: Any, *, kind: str, request_scope: Mapping[str, Any]) -> dict[str, Any]:
    artifact = getattr(result, "artifact", result)
    return {**asdict(artifact), "kind": kind, "request_scope": dict(request_scope)}

__all__ = ["ADMITTED_FIRST_SEASON", "ADMITTED_LAST_SEASON", "LEVEL_SPECS", "NO_PLAY_SEASONS",
    "IncompleteMilbPayload", "MilbIngestError", "StatsApiMilbClient", "aggregate_player_seasons",
    "artifact_dict", "arrival_eligibility", "canonical_level", "canonical_level_with_affiliation",
    "classification_era", "discover_teams", "normalize_game",
    "normalize_roster", "resolve_schedule_lifecycles", "schedule_games", "ScheduleResolution",
    "ScheduleSelection", "union_population", "validate_admitted_window"]
