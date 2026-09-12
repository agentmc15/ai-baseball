"""MLB StatsAPI identity adapter using only admitted endpoint policies."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urlencode

from baseball_core.storage import ImmutableRawStore
from baseball_core.transport import PolicyTransport, SourcePolicies

from baseball_core.identity import (
    Affiliation, EventCategory, IdentityRegistry, Organization, RosterEvent, Team,
    Venue, load_identity_config, stable_internal_id,
)

SOURCE_ID = "mlb_statsapi"
TEAMS_ENDPOINT = "sports_teams_schedule"
IDENTITY_ENDPOINT = "rosters_transactions_people"


class StatsApiIdentityError(ValueError):
    pass


@dataclass(frozen=True)
class RegistryBatch:
    organizations: tuple[Organization, ...]
    teams: tuple[Team, ...]
    affiliations: tuple[Affiliation, ...]
    venues: tuple[Venue, ...]


def _payload(value: bytes | Mapping[str, Any]) -> Mapping[str, Any]:
    if isinstance(value, bytes):
        try:
            value = json.loads(value)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise StatsApiIdentityError("StatsAPI payload is not valid JSON") from exc
    if not isinstance(value, Mapping):
        raise StatsApiIdentityError("StatsAPI payload must be an object")
    return value


def normalize_teams(value: bytes | Mapping[str, Any], *, season: int,
                    level_id: str, source_revision: str) -> RegistryBatch:
    doc = _payload(value)
    raw_teams = doc.get("teams")
    if not isinstance(raw_teams, list):
        raise StatsApiIdentityError("StatsAPI teams payload lacks teams array")
    valid_from, valid_through = date(season, 1, 1), date(season, 12, 31)
    organizations: dict[str, Organization] = {}
    teams: list[Team] = []
    affiliations: list[Affiliation] = []
    venues: dict[str, Venue] = {}
    for raw in raw_teams:
        if not isinstance(raw, Mapping) or not isinstance(raw.get("id"), int):
            raise StatsApiIdentityError("team row lacks integer id")
        team_external = raw["id"]
        parent_external = raw.get("parentOrgId") or (team_external if level_id == "MLB" else None)
        if not isinstance(parent_external, int):
            continue
        team_id = stable_internal_id("team", SOURCE_ID, team_external)
        organization_id = stable_internal_id("org", SOURCE_ID, parent_external)
        venue = raw.get("venue") if isinstance(raw.get("venue"), Mapping) else {}
        league = raw.get("league") if isinstance(raw.get("league"), Mapping) else {}
        venue_id = None
        if isinstance(venue.get("id"), int):
            venue_id = stable_internal_id("venue", SOURCE_ID, venue["id"])
            venues[venue_id] = Venue(venue_id=venue_id,
                name=str(venue.get("name") or f"MLBAM venue {venue['id']}"),
                valid_from=valid_from, valid_through=valid_through)
        league_external = league.get("id")
        league_id = (stable_internal_id("league", SOURCE_ID, league_external)
                     if isinstance(league_external, int) else f"level:{level_id}")
        teams.append(Team(team_id=team_id,
            name=str(raw.get("name") or raw.get("teamName") or f"MLBAM team {team_external}"),
            level_id=level_id, league_id=league_id,
            valid_from=valid_from, valid_through=valid_through))
        affiliations.append(Affiliation(team_id=team_id, organization_id=organization_id,
            level_id=level_id, league_id=league_id, venue_id=venue_id,
            valid_from=valid_from, valid_through=valid_through,
            source_id=SOURCE_ID, source_revision=source_revision))
        if level_id == "MLB":
            organizations[organization_id] = Organization(
                organization_id=organization_id,
                name=str(raw.get("name") or f"MLBAM organization {parent_external}"),
                franchise_id=stable_internal_id("franchise", SOURCE_ID,
                                                raw.get("franchiseId") or parent_external),
                valid_from=valid_from, valid_through=valid_through)
    return RegistryBatch(tuple(organizations.values()), tuple(teams),
                         tuple(affiliations), tuple(venues.values()))


def roles_from_position(position: Mapping[str, Any] | None) -> frozenset[str]:
    value = "" if not position else " ".join(
        str(position.get(key, "")) for key in ("type", "name", "abbreviation")
    ).lower()
    if "two-way" in value:
        return frozenset({"hitter", "pitcher"})
    if "pitcher" in value or value.strip() in {"p", "sp", "rp"}:
        return frozenset({"pitcher"})
    return frozenset({"hitter"})


def ingest_people(value: bytes | Mapping[str, Any], registry: IdentityRegistry, *,
                  season: int, source_revision: str,
                  organization_id: str | None = None, level_id: str | None = None,
                  payload_reference: str = "inline") -> frozenset[str]:
    doc = _payload(value)
    entries = doc.get("roster", doc.get("people", []))
    if not isinstance(entries, list):
        raise StatsApiIdentityError("people/roster payload lacks an array")
    participants: set[str] = set()
    for entry in entries:
        if not isinstance(entry, Mapping):
            continue
        person = entry.get("person", entry)
        if not isinstance(person, Mapping):
            continue
        position = entry.get("position") or person.get("primaryPosition")
        bat_side = person.get("batSide") if isinstance(person.get("batSide"), Mapping) else {}
        pitch_hand = person.get("pitchHand") if isinstance(person.get("pitchHand"), Mapping) else {}
        admitted = registry.admit(provider=SOURCE_ID, external_id=person.get("id"),
            display_name=str(person.get("fullName") or person.get("displayName") or "Unresolved person"),
            roles=roles_from_position(position if isinstance(position, Mapping) else None),
            valid_from=date(season, 1, 1), source_revision=source_revision, season=season,
            bats=bat_side.get("code"), throws=pitch_hand.get("code"),
            mlb_debut=date.fromisoformat(person["mlbDebutDate"]) if person.get("mlbDebutDate") else None,
            organization_id=organization_id, level_id=level_id,
            payload_reference=payload_reference)
        if admitted is not None:
            participants.add(admitted.person_id)
    return frozenset(participants)


def classify_transaction(raw: Mapping[str, Any], config: Mapping[str, Any]) -> EventCategory:
    code = str(raw.get("typeCode") or "").upper()
    description = str(raw.get("description") or raw.get("typeDesc") or "").lower()
    description_matches: list[tuple[int, int, Mapping[str, Any]]] = []
    code_matches: list[tuple[int, Mapping[str, Any]]] = []
    for position, rule in enumerate(config.get("transaction_rules", [])):
        matched_tokens = [
            token for token in rule.get("description_contains", [])
            if re.search(rf"\b{re.escape(str(token).lower())}\b", description)
        ]
        if matched_tokens:
            description_matches.append((max(map(len, matched_tokens)), -position, rule))
        if code and code in rule.get("type_codes", []):
            code_matches.append((position, rule))
    # Provider descriptions carry the specific semantic. Longest phrase wins so
    # "rehab assignment ended" cannot be swallowed by "rehab assignment".
    if description_matches:
        return EventCategory(max(description_matches, key=lambda item: item[:2])[2]["category"])
    if code_matches:
        return EventCategory(min(code_matches, key=lambda item: item[0])[1]["category"])
    return EventCategory.UNKNOWN


def normalize_transactions(value: bytes | Mapping[str, Any], *,
                           config: Mapping[str, Any], source_revision: str,
                           team_context: Mapping[int, tuple[str, str]] | None = None,
                           first_progressions: frozenset[str] = frozenset()) -> tuple[RosterEvent, ...]:
    rows = _payload(value).get("transactions")
    if not isinstance(rows, list):
        raise StatsApiIdentityError("transaction payload lacks transactions array")
    events: list[RosterEvent] = []
    for raw in rows:
        if not isinstance(raw, Mapping) or not isinstance(raw.get("person"), Mapping):
            continue
        person_external = raw["person"].get("id")
        when = raw.get("effectiveDate") or raw.get("date")
        if person_external is None or not when:
            continue
        instant = datetime.fromisoformat(str(when).replace("Z", "+00:00"))
        if instant.tzinfo is None:
            instant = instant.replace(tzinfo=timezone.utc)
        from_team = raw.get("fromTeam") if isinstance(raw.get("fromTeam"), Mapping) else {}
        to_team = raw.get("toTeam") if isinstance(raw.get("toTeam"), Mapping) else {}
        from_external = from_team.get("id") if isinstance(from_team.get("id"), int) else None
        to_external = to_team.get("id") if isinstance(to_team.get("id"), int) else None
        context = team_context or {}
        person_id = stable_internal_id("person", SOURCE_ID, person_external)
        if from_external not in context and to_external not in context:
            continue
        from_org, from_level = context.get(from_external, (None, None))
        to_org, to_level = context.get(to_external, (None, None))
        category = classify_transaction(raw, config)
        # A provider description alone cannot safely assert a trade/promotion without
        # the effective-dated team-to-organization context needed by that semantic.
        if category is EventCategory.TRADE and (not from_org or not to_org or from_org == to_org):
            category = EventCategory.UNKNOWN
        if category is EventCategory.PROMOTION and (
            not from_level or not to_level or from_level == to_level or from_org != to_org
        ):
            category = EventCategory.UNKNOWN
        if category is EventCategory.ASSIGNMENT and from_org and from_org == to_org:
            ranks = config.get("level_rank", {})
            if ranks.get(to_level, 0) > ranks.get(from_level, 0):
                category = EventCategory.PROMOTION
        event_key = str(
            f"{raw['id']}:{person_external}" if raw.get("id") is not None
            else f"{person_external}:{when}:{raw.get('typeCode')}:{from_external}:{to_external}"
        )
        events.append(RosterEvent(
            event_id=stable_internal_id("roster-event", SOURCE_ID,
                event_key),
            person_id=person_id,
            category=category, effective_at=instant,
            from_organization_id=from_org, to_organization_id=to_org,
            from_team_id=stable_internal_id("team", SOURCE_ID, from_external)
                if from_external is not None else None,
            to_team_id=stable_internal_id("team", SOURCE_ID, to_external)
                if to_external is not None else None,
            from_level_id=from_level, to_level_id=to_level,
            first_prospect_progression=event_key in first_progressions,
            source_id=SOURCE_ID, source_revision=source_revision))
    return tuple(events)


class StatsApiIdentityClient:
    """All production identity requests pass through the admitted transport."""

    def __init__(self, transport: PolicyTransport, config: Mapping[str, Any], *,
                 refresh: bool = False):
        self.transport, self.config = transport, config
        self.refresh = refresh
        self._cache_by_url: dict[str, Any] = {}
        raw_root = transport.store.root / "raw" / SOURCE_ID
        if raw_root.is_dir():
            for path in raw_root.rglob("*.json"):
                try:
                    artifact = transport.store.load(path.relative_to(transport.store.root))
                except Exception:
                    continue
                prior = self._cache_by_url.get(artifact.request_url)
                if prior is None or artifact.retrieved_at > prior.retrieved_at:
                    self._cache_by_url[artifact.request_url] = artifact

    def _fetch(self, endpoint_id: str, url: str):
        cached = self._cache_by_url.get(url)
        return self.transport.fetch(
            SOURCE_ID, endpoint_id, url,
            cache_metadata=(cached.metadata_path
                            if cached is not None and not self.refresh else None),
        )

    @classmethod
    def create(cls, *, root: Path, source_registry: Path,
               identity_config: Path, offline: bool = False,
               refresh: bool = False) -> "StatsApiIdentityClient":
        if offline and refresh:
            raise StatsApiIdentityError("identity refresh requires online mode")
        policies = SourcePolicies.from_file(source_registry)
        transport = PolicyTransport(policies, ImmutableRawStore(root), offline=offline)
        return cls(transport, load_identity_config(identity_config), refresh=refresh)

    def fetch_teams(self, *, sport_id: int, season: int):
        query = urlencode({"sportId": sport_id, "season": season,
                           "hydrate": "venue,league,division"})
        return self._fetch(TEAMS_ENDPOINT,
                           f"https://statsapi.mlb.com/api/v1/teams?{query}")

    def fetch_roster(self, *, team_external_id: int, season: int):
        query = urlencode({"rosterType": "fullSeason", "season": season})
        return self._fetch(IDENTITY_ENDPOINT,
                           f"https://statsapi.mlb.com/api/v1/teams/{team_external_id}/roster?{query}")

    def fetch_transactions(self, *, start_date: date, end_date: date):
        query = urlencode({"startDate": start_date.isoformat(), "endDate": end_date.isoformat()})
        return self._fetch(IDENTITY_ENDPOINT,
                           f"https://statsapi.mlb.com/api/v1/transactions?{query}")
