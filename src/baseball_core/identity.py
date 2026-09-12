"""Provider-neutral identity, affiliation, and roster timeline contracts.

The module contains no team-specific branches. Provider identifiers and transaction
vocabulary enter through versioned configuration and remain external crosswalks.
"""

from __future__ import annotations

import json
import uuid
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime, timezone
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any, Iterable, Mapping, Sequence

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


IDENTITY_NAMESPACE = uuid.UUID("98342a40-42d8-5ad5-974c-73f6c8187671")


class IdentityError(ValueError):
    """Raised when identity input would make the canonical registry ambiguous."""


class ReviewState(StrEnum):
    ACCEPTED = "accepted"
    PENDING = "pending"
    CONFLICT = "conflict"


class EventCategory(StrEnum):
    TRADE = "trade"
    PROMOTION = "promotion"
    REHAB_ASSIGNMENT = "rehab_assignment"
    REHAB_RETURN = "rehab_return"
    OPTION_ASSIGNMENT = "option_assignment"
    RELEASE = "release"
    SIGN = "sign"
    ASSIGNMENT = "assignment"
    UNKNOWN = "unknown"


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must be timezone-aware")
    return value.astimezone(timezone.utc)


def stable_internal_id(kind: str, provider: str, external_id: str | int) -> str:
    """Create a provider-namespaced durable ID; names are never identity keys."""
    provider_value = str(provider).strip().lower()
    external_value = str(external_id).strip()
    if not kind or not provider_value or not external_value:
        raise IdentityError("stable ids require kind, provider, and external id")
    token = uuid.uuid5(IDENTITY_NAMESPACE, f"{kind}:{provider_value}:{external_value}")
    return f"{kind}-{token}"


class FrozenModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Organization(FrozenModel):
    organization_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    franchise_id: str = Field(min_length=1)
    valid_from: date
    valid_through: date | None = None


class Venue(FrozenModel):
    venue_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    valid_from: date
    valid_through: date | None = None


class Team(FrozenModel):
    team_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    level_id: str = Field(min_length=1)
    league_id: str = Field(min_length=1)
    valid_from: date
    valid_through: date | None = None


class Affiliation(FrozenModel):
    team_id: str = Field(min_length=1)
    organization_id: str = Field(min_length=1)
    level_id: str = Field(min_length=1)
    league_id: str = Field(min_length=1)
    venue_id: str | None = None
    valid_from: date
    valid_through: date | None = None
    source_id: str = Field(min_length=1)
    source_revision: str = Field(min_length=1)

    @model_validator(mode="after")
    def ordered(self) -> "Affiliation":
        if self.valid_through is not None and self.valid_through < self.valid_from:
            raise ValueError("affiliation validity range is reversed")
        return self


class Person(FrozenModel):
    person_id: str = Field(min_length=1)
    display_name: str = Field(min_length=1)
    bats: str | None = None
    throws: str | None = None
    roles: frozenset[str] = Field(min_length=1)
    mlb_debut: date | None = None

    @field_validator("roles")
    @classmethod
    def known_roles(cls, value: frozenset[str]) -> frozenset[str]:
        allowed = {"hitter", "pitcher", "unknown"}
        if not value <= allowed:
            raise ValueError("person roles must be hitter, pitcher, and/or unknown")
        return value


class ExternalId(FrozenModel):
    provider: str = Field(min_length=1)
    external_id: str = Field(min_length=1)
    person_id: str = Field(min_length=1)
    valid_from: date
    valid_through: date | None = None
    match_method: str = Field(min_length=1)
    confidence: Annotated[float, Field(ge=0, le=1)]
    source_revision: str = Field(min_length=1)
    review_state: ReviewState


class RosterEvent(FrozenModel):
    event_id: str = Field(min_length=1)
    person_id: str = Field(min_length=1)
    category: EventCategory
    effective_at: datetime
    from_organization_id: str | None = None
    to_organization_id: str | None = None
    from_team_id: str | None = None
    to_team_id: str | None = None
    from_level_id: str | None = None
    to_level_id: str | None = None
    first_prospect_progression: bool = False
    source_id: str = Field(min_length=1)
    source_revision: str = Field(min_length=1)

    @field_validator("effective_at")
    @classmethod
    def aware(cls, value: datetime) -> datetime:
        return _utc(value)

    @model_validator(mode="after")
    def semantics(self) -> "RosterEvent":
        if self.category is EventCategory.TRADE:
            if not self.from_organization_id or not self.to_organization_id:
                raise ValueError("trade requires both organizations")
            if self.from_organization_id == self.to_organization_id:
                raise ValueError("trade must change organization")
        if self.category is EventCategory.PROMOTION:
            if not self.from_level_id or not self.to_level_id or self.from_level_id == self.to_level_id:
                raise ValueError("promotion must change level")
            if self.from_organization_id != self.to_organization_id:
                raise ValueError("promotion cannot change organization")
        if self.category in {
            EventCategory.REHAB_ASSIGNMENT,
            EventCategory.REHAB_RETURN,
            EventCategory.OPTION_ASSIGNMENT,
        } and self.first_prospect_progression:
            raise ValueError("rehab/option movement is not first prospect progression")
        return self


class RosterInterval(FrozenModel):
    person_id: str
    organization_id: str | None
    team_id: str | None
    level_id: str | None
    assignment_kind: str
    valid_from: datetime
    valid_through: datetime | None = None

    @field_validator("valid_from", "valid_through")
    @classmethod
    def aware(cls, value: datetime | None) -> datetime | None:
        return None if value is None else _utc(value)


class QuarantineRecord(FrozenModel):
    quarantine_id: str
    reason: str
    provider: str
    external_id: str | None
    organization_id: str | None
    level_id: str | None
    season: int
    payload_reference: str


class TimelineQuarantineRecord(FrozenModel):
    """A same-time event group that lacks evidence for one terminal state."""

    quarantine_id: str
    reason: str
    person_id: str
    effective_at: datetime
    event_ids: tuple[str, ...] = Field(min_length=1)
    source_ids: tuple[str, ...] = Field(min_length=1)
    source_revisions: tuple[str, ...] = Field(min_length=1)

    @field_validator("effective_at")
    @classmethod
    def aware(cls, value: datetime) -> datetime:
        return _utc(value)


@dataclass(frozen=True)
class TimelineBuildResult(Sequence[RosterInterval]):
    """Roster intervals plus ambiguity records, while preserving list-like reads."""

    intervals: tuple[RosterInterval, ...]
    quarantine: tuple[TimelineQuarantineRecord, ...] = ()

    def __len__(self) -> int:
        return len(self.intervals)

    def __getitem__(self, index: int | slice) -> RosterInterval | tuple[RosterInterval, ...]:
        return self.intervals[index]

    def __iter__(self) -> Iterator[RosterInterval]:
        return iter(self.intervals)

    def quarantine_counts(self) -> list[dict[str, Any]]:
        return [
            {"reason": reason, "count": count}
            for reason, count in sorted(Counter(row.reason for row in self.quarantine).items())
        ]


class IdentityRegistry:
    """In-memory identity registry with conflict quarantine and no name merging."""

    def __init__(self) -> None:
        self.people: dict[str, Person] = {}
        self.external_ids: list[ExternalId] = []
        self.quarantine: list[QuarantineRecord] = []
        self._quarantine_ids: set[str] = set()
        self._external_to_person: dict[tuple[str, str], str] = {}

    def admit(
        self,
        *,
        provider: str,
        external_id: str | int | None,
        display_name: str,
        roles: Iterable[str],
        valid_from: date,
        source_revision: str,
        season: int,
        bats: str | None = None,
        throws: str | None = None,
        mlb_debut: date | None = None,
        organization_id: str | None = None,
        level_id: str | None = None,
        payload_reference: str = "inline",
    ) -> Person | None:
        provider_key = provider.strip().lower()
        external_key = None if external_id is None else str(external_id).strip()
        if not external_key:
            self._quarantine("unresolved_external_id", provider_key, None, organization_id, level_id, season, payload_reference)
            return None
        key = (provider_key, external_key)
        person_id = self._external_to_person.get(key) or stable_internal_id("person", provider_key, external_key)
        existing = self.people.get(person_id)
        incoming_roles = frozenset(roles)
        if existing is not None and (
            existing.display_name != display_name
            or (existing.mlb_debut and mlb_debut and existing.mlb_debut != mlb_debut)
        ):
            self._quarantine("conflicting_external_identity", provider_key, external_key, organization_id, level_id, season, payload_reference)
            return None
        combined_roles = incoming_roles | (existing.roles if existing else frozenset())
        if len(combined_roles) > 1:
            combined_roles = combined_roles - {"unknown"}
        person = Person(
            person_id=person_id,
            display_name=display_name,
            bats=bats or (existing.bats if existing else None),
            throws=throws or (existing.throws if existing else None),
            roles=combined_roles,
            mlb_debut=mlb_debut or (existing.mlb_debut if existing else None),
        )
        self.people[person_id] = person
        self._external_to_person[key] = person_id
        if not any(row.provider == provider_key and row.external_id == external_key for row in self.external_ids):
            self.external_ids.append(ExternalId(
                provider=provider_key,
                external_id=external_key,
                person_id=person_id,
                valid_from=valid_from,
                match_method="provider_exact",
                confidence=1.0,
                source_revision=source_revision,
                review_state=ReviewState.ACCEPTED,
            ))
        return person

    def _quarantine(self, reason: str, provider: str, external_id: str | None,
                    organization_id: str | None, level_id: str | None, season: int,
                    payload_reference: str) -> None:
        key = f"{reason}:{provider}:{external_id}:{organization_id}:{level_id}:{season}:{payload_reference}"
        quarantine_id = stable_internal_id("quarantine", "local", key)
        if quarantine_id in self._quarantine_ids:
            return
        self._quarantine_ids.add(quarantine_id)
        self.quarantine.append(QuarantineRecord(
            quarantine_id=quarantine_id, reason=reason,
            provider=provider, external_id=external_id, organization_id=organization_id,
            level_id=level_id, season=season, payload_reference=payload_reference,
        ))

    def quarantine_counts(self) -> list[dict[str, Any]]:
        counts = Counter((row.organization_id or "unresolved", row.level_id or "unresolved", row.season, row.reason) for row in self.quarantine)
        return [
            {"organization_id": key[0], "level_id": key[1], "season": key[2], "reason": key[3], "count": count}
            for key, count in sorted(counts.items())
        ]

    def quarantine_unresolved(self, *, reason: str, provider: str,
                              external_id: str | int | None, season: int,
                              payload_reference: str,
                              organization_id: str | None = None,
                              level_id: str | None = None) -> None:
        self._quarantine(reason, provider,
                         None if external_id is None else str(external_id),
                         organization_id, level_id, season, payload_reference)


class AffiliationRegistry:
    def __init__(self, periods: Iterable[Affiliation]):
        self.periods = tuple(sorted(periods, key=lambda row: (row.team_id, row.valid_from)))
        previous: dict[str, Affiliation] = {}
        for row in self.periods:
            prior = previous.get(row.team_id)
            if prior and (prior.valid_through is None or row.valid_from <= prior.valid_through):
                raise IdentityError(f"overlapping affiliation periods for {row.team_id}")
            previous[row.team_id] = row

    def at(self, team_id: str, when: date) -> Affiliation | None:
        matches = [row for row in self.periods if row.team_id == team_id and row.valid_from <= when and (row.valid_through is None or when <= row.valid_through)]
        return matches[0] if matches else None


_AMBIGUOUS = object()


def _apply_roster_event(
    event: RosterEvent,
    current: tuple[str | None, str | None, str | None, str] | None,
) -> tuple[str | None, str | None, str | None, str] | None | object:
    if current is None:
        if event.category is EventCategory.RELEASE:
            return None
        if event.category not in {EventCategory.SIGN, EventCategory.TRADE} and any((
            event.from_organization_id, event.from_team_id, event.from_level_id,
        )):
            return _AMBIGUOUS
        org, team, level, _kind = (None, None, None, "regular")
    else:
        org, team, level, _kind = current
        for observed, expected in (
            (org, event.from_organization_id),
            (team, event.from_team_id),
            (level, event.from_level_id),
        ):
            if expected is not None and observed is not None and expected != observed:
                return _AMBIGUOUS

    if event.category is EventCategory.RELEASE:
        return None
    new_org = event.to_organization_id or org
    if event.category in {EventCategory.TRADE, EventCategory.SIGN}:
        new_team = event.to_team_id
    else:
        new_team = event.to_team_id or team
    new_level = event.to_level_id or level
    if new_org is None and new_team is None and new_level is None:
        return _AMBIGUOUS
    new_kind = {
        EventCategory.REHAB_ASSIGNMENT: "rehab",
        EventCategory.OPTION_ASSIGNMENT: "option",
        EventCategory.PROMOTION: (
            "prospect_progression" if event.first_prospect_progression else "promotion"
        ),
    }.get(event.category, "regular")
    return (new_org, new_team, new_level, new_kind)


def _reconcile_same_time_group(
    group: Sequence[RosterEvent],
    prior: tuple[str | None, str | None, str | None, str, datetime] | None,
) -> tuple[str | None, str | None, str | None, str] | None | object:
    start = None if prior is None else prior[:4]
    if len(group) == 1:
        return _apply_roster_event(group[0], start)
    if len(group) > 8:
        return _AMBIGUOUS

    terminals: set[tuple[str | None, str | None, str | None, str] | None] = set()

    def visit(
        remaining: tuple[RosterEvent, ...],
        current: tuple[str | None, str | None, str | None, str] | None,
    ) -> None:
        if len(terminals) > 1:
            return
        if not remaining:
            terminals.add(current)
            return
        for index, event in enumerate(remaining):
            next_state = _apply_roster_event(event, current)
            if next_state is _AMBIGUOUS:
                continue
            visit(remaining[:index] + remaining[index + 1 :], next_state)

    visit(tuple(group), start)
    return next(iter(terminals)) if len(terminals) == 1 else _AMBIGUOUS


def build_roster_intervals(
    events: Iterable[RosterEvent],
    *,
    initial: Mapping[str, tuple[str | None, str | None, str | None, datetime]] | None = None,
) -> TimelineBuildResult:
    """Fold events without inventing order inside an imprecise timestamp.

    Exact semantic repeats are collapsed. Distinct same-time events are accepted only
    when their explicit from/to evidence permits one terminal state. Otherwise the
    group is quarantined and any known prior interval is closed at that timestamp.
    """
    state: dict[str, tuple[str | None, str | None, str | None, str, datetime]] = {}
    output: list[RosterInterval] = []
    quarantine: list[TimelineQuarantineRecord] = []
    for person_id, (org, team, level, start) in (initial or {}).items():
        state[person_id] = (org, team, level, "regular", _utc(start))

    unique: dict[tuple[Any, ...], RosterEvent] = {}
    for event in events:
        signature = (
            event.person_id, event.category, event.effective_at,
            event.from_organization_id, event.to_organization_id,
            event.from_team_id, event.to_team_id,
            event.from_level_id, event.to_level_id,
            event.first_prospect_progression,
        )
        current = unique.get(signature)
        if current is None or event.event_id < current.event_id:
            unique[signature] = event

    groups: dict[tuple[str, datetime], list[RosterEvent]] = {}
    for event in unique.values():
        groups.setdefault((event.person_id, event.effective_at), []).append(event)

    for (person_id, effective_at), group in sorted(groups.items()):
        prior = state.pop(person_id, None)
        if prior is not None:
            if prior[4] < effective_at:
                output.append(RosterInterval(
                    person_id=person_id, organization_id=prior[0], team_id=prior[1],
                    level_id=prior[2], assignment_kind=prior[3], valid_from=prior[4],
                    valid_through=effective_at,
                ))
            elif prior[4] > effective_at:
                raise IdentityError(f"events precede initial roster state for {person_id}")

        terminal = _reconcile_same_time_group(group, prior)
        if terminal is _AMBIGUOUS:
            event_ids = tuple(sorted(event.event_id for event in group))
            token = f"{person_id}:{effective_at.isoformat()}:{':'.join(event_ids)}"
            quarantine.append(TimelineQuarantineRecord(
                quarantine_id=stable_internal_id("timeline-quarantine", "local", token),
                reason="ambiguous_same_time_roster_events",
                person_id=person_id,
                effective_at=effective_at,
                event_ids=event_ids,
                source_ids=tuple(sorted({event.source_id for event in group})),
                source_revisions=tuple(sorted({event.source_revision for event in group})),
            ))
            continue
        if terminal is not None:
            state[person_id] = (*terminal, effective_at)
    for person_id, row in state.items():
        output.append(RosterInterval(person_id=person_id, organization_id=row[0], team_id=row[1], level_id=row[2], assignment_kind=row[3], valid_from=row[4]))
    intervals = tuple(sorted(output, key=lambda row: (row.person_id, row.valid_from)))
    return TimelineBuildResult(intervals=intervals, quarantine=tuple(quarantine))


def historical_participant_ids(*collections: Iterable[str]) -> frozenset[str]:
    """Union every observed historical participant lane; never select a current roster only."""
    return frozenset(value for collection in collections for value in collection)


def roster_at(intervals: Iterable[RosterInterval], person_id: str,
              when: datetime) -> RosterInterval | None:
    """Return the half-open assignment interval active at an exact UTC instant."""
    instant = _utc(when)
    matches = [row for row in intervals if row.person_id == person_id
               and row.valid_from <= instant
               and (row.valid_through is None or instant < row.valid_through)]
    if len(matches) > 1:
        raise IdentityError(f"overlapping roster intervals for {person_id}")
    return matches[0] if matches else None


def load_identity_config(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if value.get("schema_version") != "1.0.0" or not value.get("sports"):
        raise IdentityError("unsupported or empty identity mapping config")
    return value


def require_complete_mlb_organizations(
    organizations: Sequence[Organization], *, expected: int
) -> None:
    unique = {row.organization_id for row in organizations}
    if len(unique) != expected:
        raise IdentityError(f"MLB organization completeness failed: expected {expected}, observed {len(unique)}")


__all__ = [
    "Affiliation", "AffiliationRegistry", "EventCategory", "ExternalId",
    "IdentityError", "IdentityRegistry", "Organization", "Person",
    "QuarantineRecord", "ReviewState", "RosterEvent", "RosterInterval", "Team",
    "TimelineBuildResult", "TimelineQuarantineRecord", "Venue",
    "build_roster_intervals", "historical_participant_ids", "load_identity_config",
    "require_complete_mlb_organizations", "roster_at", "stable_internal_id",
]
