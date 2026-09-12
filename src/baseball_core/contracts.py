"""Canonical data contracts shared by every baseball domain package.

The models deliberately describe evidence, time, units, and missingness before
they describe domain-specific columns.  Domain packages may extend them, but may
not weaken these fields or reinterpret a provider metric as a canonical metric.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import StrEnum
from typing import Annotated, Any, Iterable, Mapping

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


CANONICAL_TABLES = (
    "person",
    "external_id",
    "team_affiliation",
    "roster_event",
    "game",
    "team_game",
    "player_game_batting",
    "player_game_pitching",
    "plate_appearance",
    "pitch",
    "tracking_observation",
    "coverage",
    "source_snapshot",
    "feature_snapshot",
    "label",
    "model_release",
    "forecast",
    "scenario",
    "evaluation",
)


class Missingness(StrEnum):
    OBSERVED = "observed"
    MEASURED_ZERO = "measured_zero"
    MISSING = "missing"
    STRUCTURALLY_UNAVAILABLE = "structurally_unavailable"
    DENIED = "denied"
    DELAYED = "delayed"
    NOT_APPLICABLE = "not_applicable"


class AvailabilityProvenance(StrEnum):
    EXACT_SOURCE_TIME = "exact_source_time"
    ARCHIVED_RETRIEVAL = "archived_retrieval"
    RETROSPECTIVE = "retrospective"
    UNKNOWN = "unknown"


def require_utc(value: datetime, field: str = "timestamp") -> datetime:
    """Return a UTC instant, rejecting naive timestamps rather than guessing."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


class EvidenceRecord(BaseModel):
    """C1-C4 envelope required on a versioned source observation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    record_id: str = Field(min_length=1)
    source_id: str = Field(min_length=1)
    source_revision: str = Field(min_length=1)
    payload_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    effective_at: datetime
    available_at: datetime | None
    retrieved_at: datetime
    availability_provenance: AvailabilityProvenance
    metric: str = Field(min_length=1)
    value: int | float | str | bool | None
    unit: str | None
    missingness: Missingness = Missingness.OBSERVED
    provider_metric: str | None = None
    method_version: str | None = None
    measurement_era: str | None = None

    @field_validator("effective_at", "available_at", "retrieved_at")
    @classmethod
    def timestamps_are_aware(cls, value: datetime | None) -> datetime | None:
        return None if value is None else require_utc(value)

    @model_validator(mode="after")
    def evidence_is_coherent(self) -> "EvidenceRecord":
        if self.available_at is None:
            if self.availability_provenance not in {
                AvailabilityProvenance.UNKNOWN,
                AvailabilityProvenance.RETROSPECTIVE,
            }:
                raise ValueError("known availability provenance requires available_at")
        elif self.available_at > self.retrieved_at:
            raise ValueError("available_at cannot follow retrieved_at")

        observed = self.missingness in {Missingness.OBSERVED, Missingness.MEASURED_ZERO}
        if observed and self.value is None:
            raise ValueError("observed values cannot be null")
        if not observed and self.value is not None:
            raise ValueError("non-observed missingness must carry a null value")
        if self.missingness is Missingness.MEASURED_ZERO and self.value != 0:
            raise ValueError("measured_zero must carry numeric zero")
        if observed and not self.unit:
            raise ValueError("observed values require an explicit unit")
        if self.provider_metric and self.method_version:
            raise ValueError("provider metrics cannot be relabeled as local methods")
        return self


class PitchingWorkload(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    outs: Annotated[int, Field(strict=True, ge=0)]
    batters_faced: Annotated[int, Field(strict=True, ge=0)]

class CoverageRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    source_id: str = Field(min_length=1)
    season: Annotated[int, Field(strict=True, ge=1800, le=2200)]
    level: str = Field(min_length=1)
    metric: str = Field(min_length=1)
    eligible: Annotated[int, Field(strict=True, ge=0)]
    observed: Annotated[int, Field(strict=True, ge=0)]
    missingness: Missingness
    lane: str = Field(min_length=1)
    lane_reason: str = Field(min_length=1)
    measurement_era: str | None = None

    @model_validator(mode="after")
    def observed_does_not_exceed_eligible(self) -> "CoverageRecord":
        if self.observed > self.eligible:
            raise ValueError("observed cannot exceed eligible")
        return self


@dataclass(frozen=True)
class TableContract:
    name: str
    grain: tuple[str, ...]
    unique: tuple[str, ...]


TABLE_CONTRACTS: Mapping[str, TableContract] = {
    name: TableContract(name=name, grain=(f"{name}_id",), unique=(f"{name}_id",))
    for name in CANONICAL_TABLES
}
TABLE_CONTRACTS = {
    **TABLE_CONTRACTS,
    "external_id": TableContract("external_id", ("provider", "external_id", "valid_from"), ("provider", "external_id", "valid_from")),
    "team_affiliation": TableContract("team_affiliation", ("team_id", "valid_from"), ("team_id", "valid_from")),
    "game": TableContract("game", ("source_id", "source_game_id"), ("source_id", "source_game_id")),
    "team_game": TableContract("team_game", ("game_id", "team_id"), ("game_id", "team_id")),
    "player_game_batting": TableContract("player_game_batting", ("game_id", "person_id", "team_id"), ("game_id", "person_id", "team_id")),
    "player_game_pitching": TableContract("player_game_pitching", ("game_id", "person_id", "team_id", "stint"), ("game_id", "person_id", "team_id", "stint")),
    "plate_appearance": TableContract("plate_appearance", ("game_id", "plate_appearance_id"), ("game_id", "plate_appearance_id")),
    "pitch": TableContract("pitch", ("game_id", "plate_appearance_id", "pitch_number"), ("game_id", "plate_appearance_id", "pitch_number")),
    "tracking_observation": TableContract("tracking_observation", ("source_id", "observation_id", "source_revision"), ("source_id", "observation_id", "source_revision")),
    "coverage": TableContract("coverage", ("source_id", "season", "level", "metric"), ("source_id", "season", "level", "metric")),
}


def validate_unique_rows(table: str, rows: Iterable[Mapping[str, Any]]) -> None:
    """Validate the declared canonical uniqueness key for an in-memory batch."""
    try:
        contract = TABLE_CONTRACTS[table]
    except KeyError as exc:
        raise ValueError(f"unknown canonical table: {table}") from exc
    seen: set[tuple[Any, ...]] = set()
    for index, row in enumerate(rows):
        missing = [column for column in contract.unique if column not in row]
        if missing:
            raise ValueError(f"{table}[{index}] lacks unique columns: {', '.join(missing)}")
        key = tuple(row[column] for column in contract.unique)
        if key in seen:
            raise ValueError(f"duplicate {table} key: {key!r}")
        seen.add(key)
