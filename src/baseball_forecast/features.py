"""Versioned point-in-time feature construction over canonical observations."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
import math
from typing import Any, Iterable, Literal, Mapping

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from baseball_core.contracts import require_utc


class FeatureObservation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    observation_id: str
    person_id: str
    event_at: datetime
    available_at: datetime | None = None
    retrieved_at: datetime
    source_snapshot_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_vintage: str
    values: dict[str, float | int | str | bool | None]
    game_type: str = "R"
    level_id: str | None = None
    role: str | None = None
    stat_kind: Literal["batting", "pitching"] | None = None

    @field_validator("event_at", "available_at", "retrieved_at")
    @classmethod
    def utc(cls, value: datetime | None) -> datetime | None:
        return None if value is None else require_utc(value)


class PointInTimeFeature(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: str = "1.0.0"
    feature_version: str = "universal-counts-v1"
    row_id: str
    person_id: str
    cutoff: datetime
    lookback_days: int
    observation_count: int
    features: dict[str, float | int | str | bool | None]
    max_input_event_at: datetime | None
    max_input_available_at: datetime | None
    archive_retrieved_through: datetime | None
    source_snapshot_sha256s: tuple[str, ...]
    vintage: str
    coverage: Literal["observed", "no_prior_observation", "unknown"] = "observed"

    @field_validator("cutoff", "max_input_event_at", "max_input_available_at", "archive_retrieved_through")
    @classmethod
    def utc(cls, value: datetime | None) -> datetime | None:
        return None if value is None else require_utc(value)

    @model_validator(mode="after")
    def no_future_lineage(self) -> "PointInTimeFeature":
        if self.max_input_event_at and self.max_input_event_at > self.cutoff:
            raise ValueError("feature input event follows cutoff")
        if self.max_input_available_at and self.max_input_available_at > self.cutoff:
            raise ValueError("feature input availability follows cutoff")
        return self


class FeaturePopulationMember(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    person_id: str
    eligible_at_issue: bool
    birth_date: datetime | None = None
    level_id: str | None = None
    role: str | None = None
    population_evidence_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("birth_date")
    @classmethod
    def utc(cls, value: datetime | None) -> datetime | None: return None if value is None else require_utc(value)


COUNT_FEATURES = frozenset({"plate_appearances","at_bats","runs","hits","doubles","triples",
    "home_runs","rbi","base_on_balls","strike_outs","stolen_bases","caught_stealing",
    "sac_flies","sac_bunts","total_bases","outs","batters_faced","earned_runs","appearances","starts"})


def build_asof_features(observations: Iterable[FeatureObservation], *, cutoff: datetime,
                        lookback_days: int = 1095,
                        prohibited_columns: Iterable[str] = (),
                        population: Iterable[FeaturePopulationMember] | None = None) -> tuple[PointInTimeFeature, ...]:
    """Aggregate eligible regular-season history; retrospective vintages stay marked."""
    cutoff = require_utc(cutoff)
    if lookback_days < 1:
        raise ValueError("lookback_days must be positive")
    prohibited = frozenset(prohibited_columns)
    lower = cutoff - timedelta(days=lookback_days)
    grouped: dict[str, dict[str, tuple[FeatureObservation, set[str], set[datetime]]]] = defaultdict(dict)
    for row in observations:
        if row.game_type != "R" or not lower <= row.event_at <= cutoff:
            continue
        if row.available_at is not None and row.available_at > cutoff:
            continue
        if prohibited & row.values.keys():
            raise ValueError(f"prohibited feature columns: {sorted(prohibited & row.values.keys())}")
        prior = grouped[row.person_id].get(row.observation_id)
        if prior is not None:
            prior_row, hashes, retrievals = prior
            # Immutable snapshot lineage can differ while the underlying game/player
            # observation remains identical. Availability is semantic and must agree.
            left = prior_row.model_dump(exclude={"source_snapshot_sha256", "retrieved_at", "source_vintage"})
            right = row.model_dump(exclude={"source_snapshot_sha256", "retrieved_at", "source_vintage"})
            if left != right:
                raise ValueError("conflicting canonical feature observation")
            hashes.add(row.source_snapshot_sha256); retrievals.add(row.retrieved_at)
            continue
        grouped[row.person_id][row.observation_id] = (row, {row.source_snapshot_sha256}, {row.retrieved_at})
    members = ({row.person_id: row for row in population if row.eligible_at_issue} if population is not None
               else {person_id: None for person_id in grouped})
    output = []
    for person_id, member in sorted(members.items()):
        entries = list(grouped.get(person_id, {}).values())
        rows = [entry[0] for entry in entries]
        rows.sort(key=lambda row: (row.event_at, row.observation_id))
        totals: dict[str, Any] = {}
        for row in rows:
            for key, value in row.values.items():
                if key in COUNT_FEATURES and isinstance(value, (int, float)) and not isinstance(value, bool):
                    output_key=f"{row.stat_kind}_{key}" if row.stat_kind else key
                    totals[output_key] = totals.get(output_key, 0) + value
        latest_level = next((row.level_id for row in reversed(rows) if row.level_id is not None), None)
        latest_role = next((row.role for row in reversed(rows) if row.role is not None), None)
        if member is not None:
            latest_level = latest_level or member.level_id; latest_role = latest_role or member.role
            if member.birth_date is not None: totals["age_at_issue_years"] = (cutoff-member.birth_date).total_seconds()/31557600
        totals.update({key:value for key,value in (("level_id",latest_level),("role",latest_role)) if value is not None})
        exact = [row.available_at for row in rows if row.available_at is not None]
        snapshots = tuple(sorted({digest for _, hashes, _ in entries for digest in hashes}))
        retrievals = tuple(moment for _, _, moments in entries for moment in moments)
        output.append(PointInTimeFeature(row_id=f"{person_id}:{cutoff.isoformat()}", person_id=person_id,
            cutoff=cutoff, lookback_days=lookback_days, observation_count=len(rows), features=totals,
            max_input_event_at=max((row.event_at for row in rows),default=None),
            max_input_available_at=max(exact) if exact else None,
            archive_retrieved_through=max(retrievals, default=None),
            source_snapshot_sha256s=snapshots,
            vintage=("strict_as_issued" if len(exact) == len(rows) and
                     all(row.source_vintage == "strict_as_issued" for row in rows) else "retrospective"),
            coverage="observed" if rows else "no_prior_observation"))
    return tuple(output)


class FoldPreprocessor(BaseModel):
    """Small serialization-safe preprocessing state fitted on training rows only."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    fitted_row_ids: tuple[str, ...]
    numeric_means: dict[str, float]
    categorical_levels: dict[str, tuple[str, ...]]
    preregistration_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    fold_id: str
    fit_cutoff: datetime
    population_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_snapshot_sha256s: tuple[str, ...]

    @field_validator("fit_cutoff")
    @classmethod
    def utc(cls, value: datetime) -> datetime: return require_utc(value)

    @classmethod
    def fit(cls, rows: Iterable[PointInTimeFeature], *, preregistration_sha256: str,
            fold_id: str, fit_cutoff: datetime, population_sha256: str,
            source_snapshot_sha256s: Iterable[str] = ()) -> "FoldPreprocessor":
        values = tuple(rows)
        if not values:
            raise ValueError("preprocessing needs nonempty training rows")
        numeric: dict[str, list[float]] = defaultdict(list)
        categorical: dict[str, set[str]] = defaultdict(set)
        for row in values:
            if row.cutoff > fit_cutoff: raise ValueError("training row follows fold fit cutoff")
            for key, value in row.features.items():
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    if not math.isfinite(float(value)): raise ValueError("preprocessing values must be finite")
                    numeric[key].append(float(value))
                elif value is not None: categorical[key].add(str(value))
        return cls(fitted_row_ids=tuple(row.row_id for row in values),
            numeric_means={key: sum(vals) / len(vals) for key, vals in numeric.items()},
            categorical_levels={key: tuple(sorted(vals | {"<UNKNOWN>"})) for key, vals in categorical.items()},
            preregistration_sha256=preregistration_sha256,fold_id=fold_id,fit_cutoff=fit_cutoff,
            population_sha256=population_sha256,
            source_snapshot_sha256s=tuple(sorted(set(source_snapshot_sha256s) |
                {sha for row in values for sha in row.source_snapshot_sha256s})))

    def transform(self, rows: Iterable[PointInTimeFeature]) -> tuple[dict[str, float], ...]:
        result = []
        for row in rows:
            encoded = {}
            for key, mean in self.numeric_means.items():
                value=row.features.get(key)
                missing=value is None
                encoded[key]=(mean if missing else float(value))-mean
                encoded[f"{key}__missing"]=float(missing)
            for key, levels in self.categorical_levels.items():
                value = "<UNKNOWN>" if row.features.get(key) is None else str(row.features[key])
                encoded.update({f"{key}={level}": float(value == level) for level in levels})
            result.append(encoded)
        return tuple(result)
