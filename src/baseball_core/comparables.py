"""Cutoff-safe descriptive comparable-player search."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from math import isfinite, sqrt
from typing import Iterable, Mapping


_FORBIDDEN_ROLES = {"label", "future_outcome", "forecast", "target"}


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("feature timestamps must be timezone-aware")
    return value.astimezone(timezone.utc)


@dataclass(frozen=True)
class HistoricalFeature:
    person_id: str
    feature_name: str
    value: float
    event_at: datetime
    available_at: datetime | None
    source_id: str
    role: str = "descriptor"
    season: int | None = None
    level: str | None = None
    sample_size: int | None = None
    coverage: float | None = None

    def eligible(self, cutoff: datetime) -> tuple[bool, str]:
        cutoff = _utc(cutoff)
        if not self.source_id.strip():
            return False, "source_unknown"
        if not isfinite(float(self.value)):
            return False, "non_finite_value"
        if self.sample_size is None or self.sample_size <= 0:
            return False, "sample_unknown"
        if self.coverage is None or not isfinite(float(self.coverage)) or not 0 < self.coverage <= 1:
            return False, "coverage_unknown"
        if self.role in _FORBIDDEN_ROLES:
            return False, "non_historical_feature_role"
        if self.available_at is None:
            return False, "availability_unknown"
        if _utc(self.event_at) > cutoff:
            return False, "event_after_cutoff"
        if _utc(self.available_at) > cutoff:
            return False, "available_after_cutoff"
        return True, "eligible"


@dataclass(frozen=True)
class Comparable:
    person_id: str
    distance: float
    common_feature_count: int
    requested_feature_count: int
    feature_overlap: float
    feature_sample_sizes: Mapping[str, int]
    minimum_source_coverage: float
    source_ids: tuple[str, ...]


@dataclass(frozen=True)
class ComparableResult:
    query_person_id: str
    cutoff: datetime
    features: tuple[str, ...]
    comparables: tuple[Comparable, ...]
    reference_population: tuple[str, ...]
    eligible_observations: int
    excluded_observations: int
    exclusion_reasons: dict[str, int]
    query_feature_sample_sizes: Mapping[str, int]
    query_minimum_source_coverage: float
    query_source_ids: tuple[str, ...]
    interpretation: str = "Historical feature similarity only; not a forecast or causal estimate."


def find_comparables(
    observations: Iterable[HistoricalFeature], *, query_person_id: str,
    cutoff: datetime, features: Iterable[str], limit: int = 10,
    min_common_features: int = 1,
) -> ComparableResult:
    """Rank eligible people using standardized distance over shared features."""
    if limit < 1 or min_common_features < 1:
        raise ValueError("limit and min_common_features must be positive")
    wanted = tuple(dict.fromkeys(features))
    if not wanted:
        raise ValueError("at least one feature is required")
    by_person: dict[str, dict[str, HistoricalFeature]] = {}
    excluded: dict[str, int] = {}
    eligible_count = 0
    for observation in observations:
        eligible, reason = observation.eligible(cutoff)
        if not eligible or observation.feature_name not in wanted:
            if not eligible:
                excluded[reason] = excluded.get(reason, 0) + 1
            continue
        person = by_person.setdefault(observation.person_id, {})
        if observation.feature_name in person:
            raise ValueError("duplicate eligible person/feature observation; aggregate to cutoff first")
        person[observation.feature_name] = observation
        eligible_count += 1
    if query_person_id not in by_person:
        raise ValueError("query player has no eligible requested features")
    query = by_person[query_person_id]
    reference = tuple(sorted(
        person for person, values in by_person.items()
        if person != query_person_id
        and len([feature for feature in wanted if feature in query and feature in values]) >= min_common_features
    ))
    scales: dict[str, float] = {}
    for feature in wanted:
        values = [float(person[feature].value) for person in by_person.values() if feature in person]
        if len(values) < 2:
            scales[feature] = 1.0
        else:
            mean = sum(values) / len(values)
            variance = sum((value - mean) ** 2 for value in values) / len(values)
            scales[feature] = sqrt(variance) or 1.0
    ranked: list[Comparable] = []
    for person_id in reference:
        common = [feature for feature in wanted if feature in query and feature in by_person[person_id]]
        if len(common) < min_common_features:
            continue
        distance = sqrt(sum(((float(query[f].value) - float(by_person[person_id][f].value)) / scales[f]) ** 2 for f in common) / len(common))
        evidence = [by_person[person_id][feature] for feature in common]
        ranked.append(Comparable(
            person_id, distance, len(common), len(wanted), len(common) / len(wanted),
            {feature: int(by_person[person_id][feature].sample_size) for feature in common},
            min(float(row.coverage) for row in evidence),
            tuple(sorted({row.source_id for row in evidence})),
        ))
    ranked.sort(key=lambda row: (row.distance, row.person_id))
    return ComparableResult(
        query_person_id, _utc(cutoff), wanted, tuple(ranked[:limit]), reference,
        eligible_count, sum(excluded.values()), excluded,
        {feature: int(query[feature].sample_size) for feature in wanted if feature in query},
        min(float(row.coverage) for row in query.values()),
        tuple(sorted({row.source_id for row in query.values()})),
    )
