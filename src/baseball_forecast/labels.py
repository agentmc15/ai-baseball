"""Calendar-window workload, rate, arrival, and censoring labels."""

from __future__ import annotations

from datetime import datetime
from typing import Iterable, Literal

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from baseball_core.contracts import require_utc


class OutcomeObservation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    person_id: str
    event_at: datetime
    exposure: int = 0
    successes: int = 0
    level_id: str
    assignment_kind: str = "active"
    game_type: str = "R"
    stat_kind: Literal["batting", "pitching"] = "batting"
    observation_id: str | None = None
    source_snapshot_sha256: str | None = None

    @field_validator("event_at")
    @classmethod
    def utc(cls, value: datetime) -> datetime: return require_utc(value)

    @model_validator(mode="after")
    def counts(self) -> "OutcomeObservation":
        if self.exposure < 0 or self.successes < 0 or self.successes > self.exposure:
            raise ValueError("outcome counts do not reconcile")
        if self.source_snapshot_sha256 is not None and (len(self.source_snapshot_sha256) != 64 or
                any(char not in "0123456789abcdef" for char in self.source_snapshot_sha256)):
            raise ValueError("outcome source snapshot must be a SHA-256 digest")
        return self


class PopulationMember(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    person_id: str
    eligible_at_issue: bool
    prior_history_observed: bool
    follow_up_complete: bool | None
    follow_up_complete_through: datetime | None = None
    arrival_observed_through: datetime | None = None
    veteran_mlb_debut: bool | None = None

    @field_validator("follow_up_complete_through", "arrival_observed_through")
    @classmethod
    def utc(cls, value: datetime | None) -> datetime | None: return None if value is None else require_utc(value)


class CalendarOutcomeLabel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    person_id: str
    row_id: str
    target_start: datetime
    target_end: datetime
    outcome_state: str
    workload: int | None
    successes: int | None
    conditional_rate: float | None
    arrived: bool | None
    censored: bool
    arrival_at: datetime | None = None
    time_to_arrival_days: float | None = None
    censor_time_days: float | None = None
    population_path: str

    @field_validator("target_start", "target_end", "arrival_at")
    @classmethod
    def utc(cls, value: datetime | None) -> datetime | None: return None if value is None else require_utc(value)

    @model_validator(mode="after")
    def coherent_outcome(self) -> "CalendarOutcomeLabel":
        if self.outcome_state == "unknown":
            if any(value is not None for value in (self.workload, self.successes, self.conditional_rate)):
                raise ValueError("unknown workload outcome cannot contain target values")
        elif self.outcome_state == "observed_zero":
            if self.workload != 0 or self.successes != 0 or self.conditional_rate is not None:
                raise ValueError("observed zero requires exact zero counts and no conditional rate")
        elif self.outcome_state == "observed":
            if (self.workload is None or self.workload <= 0 or self.successes is None
                    or not 0 <= self.successes <= self.workload
                    or self.conditional_rate is None
                    or abs(self.conditional_rate - self.successes / self.workload) > 1e-12):
                raise ValueError("observed outcome counts and conditional rate do not reconcile")
        else:
            raise ValueError("unsupported calendar outcome state")
        if self.arrival_at is not None and (self.arrived is not True or self.censored):
            raise ValueError("observed arrival must be an uncensored event")
        if self.arrived is False and self.arrival_at is not None:
            raise ValueError("nonarrival cannot contain an arrival time")
        return self


def build_calendar_labels(population: Iterable[PopulationMember], outcomes: Iterable[OutcomeObservation],
                          *, target_start: datetime, target_end: datetime,
                          target_level: str = "MLB",
                          target_stat_kind: Literal["batting", "pitching"]) -> tuple[CalendarOutcomeLabel, ...]:
    target_start, target_end = require_utc(target_start), require_utc(target_end)
    if target_start > target_end: raise ValueError("target window is reversed")
    canonical: dict[str, OutcomeObservation] = {}
    for row in outcomes:
        if row.game_type != "R" or not target_start <= row.event_at <= target_end:
            continue
        identity = row.observation_id or "|".join(str(value) for value in (
            row.person_id, row.event_at.isoformat(), row.level_id, row.assignment_kind,
            row.game_type, row.stat_kind, row.exposure, row.successes))
        prior = canonical.get(identity)
        if prior is not None:
            # Snapshot lineage is not part of a canonical baseball observation.
            left = prior.model_dump(exclude={"source_snapshot_sha256"})
            right = row.model_dump(exclude={"source_snapshot_sha256"})
            if left != right:
                raise ValueError(f"conflicting canonical outcome observation: {identity}")
            continue
        canonical[identity] = row
    by_person: dict[str, list[OutcomeObservation]] = {}
    for row in canonical.values():
        by_person.setdefault(row.person_id, []).append(row)
    labels = []
    for member in sorted(population, key=lambda row: row.person_id):
        if not member.eligible_at_issue or not member.prior_history_observed: continue
        path = ("veteran_return" if member.veteran_mlb_debut is True else
                "prospect_first_arrival" if member.veteran_mlb_debut is False else "debut_status_unknown")
        rows = by_person.get(member.person_id, [])
        mlb_rows = [row for row in rows if row.level_id == "MLB" and row.assignment_kind not in {"rehab", "option"}]
        observed_mlb_at=min((row.event_at for row in mlb_rows),default=None)
        arrival_at = observed_mlb_at if member.veteran_mlb_debut is not None else None
        workload_mature = (member.follow_up_complete is True and member.follow_up_complete_through is not None
                           and member.follow_up_complete_through >= target_end)
        arrival_mature = (member.veteran_mlb_debut is not None and
                          (arrival_at is not None or (member.arrival_observed_through is not None
                           and member.arrival_observed_through >= target_end)))
        if not workload_mature:
            labels.append(CalendarOutcomeLabel(person_id=member.person_id, row_id=f"{member.person_id}:{target_start.isoformat()}", target_start=target_start, target_end=target_end,
                outcome_state="unknown", workload=None, successes=None, conditional_rate=None,
                arrived=True if arrival_at else False if arrival_mature else None, arrival_at=arrival_at,
                time_to_arrival_days=((arrival_at-target_start).total_seconds()/86400 if arrival_at else None),
                censored=arrival_at is None,
                censor_time_days=((member.arrival_observed_through-target_start).total_seconds()/86400
                    if arrival_at is None and member.arrival_observed_through and
                    member.arrival_observed_through >= target_start else None),
                population_path=path)); continue
        target_rows = [row for row in rows if row.level_id == target_level and
                       row.stat_kind == target_stat_kind]
        workload, successes = sum(row.exposure for row in target_rows), sum(row.successes for row in target_rows)
        labels.append(CalendarOutcomeLabel(person_id=member.person_id, row_id=f"{member.person_id}:{target_start.isoformat()}", target_start=target_start, target_end=target_end,
            outcome_state="observed_zero" if workload == 0 else "observed", workload=workload, successes=successes,
            conditional_rate=(successes / workload if workload else None),
            arrived=(bool(mlb_rows) if member.veteran_mlb_debut is not None else None),
            censored=(not bool(mlb_rows) if member.veteran_mlb_debut is not None else True),
            arrival_at=arrival_at,time_to_arrival_days=((arrival_at-target_start).total_seconds()/86400 if arrival_at else None),
            censor_time_days=(None if arrival_at else
                (target_end-target_start).total_seconds()/86400 + 1/86400),
            population_path=path))
    return tuple(labels)
