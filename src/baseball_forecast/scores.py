"""Small dependency-free proper scores with explicit boundary behavior."""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from baseball_core.contracts import require_utc


class TrainingCensoringEstimate(BaseModel):
    """Censoring survival values fitted only on a named training population."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    time_points: tuple[float, ...]
    survival_probabilities: tuple[float, ...]
    training_population_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    fold_id: str = Field(min_length=1)
    horizon: float = Field(gt=0)
    time_unit: str = Field(min_length=1)
    fit_cutoff: datetime
    maximum_follow_up: float = Field(ge=0)

    @field_validator("fit_cutoff")
    @classmethod
    def utc(cls, value: datetime) -> datetime:
        return require_utc(value, "fit_cutoff")

    @field_validator("survival_probabilities")
    @classmethod
    def probabilities(cls, value: tuple[float, ...]) -> tuple[float, ...]:
        if not value or any(not math.isfinite(g) or not 0 <= g <= 1 for g in value):
            raise ValueError("censoring survival probabilities must be finite in [0,1]")
        return value

    @field_validator("time_points")
    @classmethod
    def ordered_times(cls, value: tuple[float, ...]) -> tuple[float, ...]:
        if not value or any(not math.isfinite(t) or t < 0 for t in value) or tuple(sorted(value)) != value or len(set(value)) != len(value):
            raise ValueError("censoring time points must be finite, unique, and ordered")
        return value

    def model_post_init(self, __context: object) -> None:
        if len(self.time_points) != len(self.survival_probabilities):
            raise ValueError("censoring curve times and probabilities must align")
        if any(right > left for left, right in zip(self.survival_probabilities, self.survival_probabilities[1:])):
            raise ValueError("censoring survival curve must be nonincreasing")

    def probability_at(self, time: float) -> float:
        if not math.isfinite(time) or time < 0:
            raise ValueError("censoring lookup time must be finite and nonnegative")
        probability = 1.0
        for point, value in zip(self.time_points, self.survival_probabilities, strict=True):
            if point > time:
                break
            probability = value
        return probability

    def probability_before(self, time: float) -> float:
        """Return G(time-), excluding censoring that occurs exactly at time."""
        if not math.isfinite(time) or time < 0:
            raise ValueError("censoring lookup time must be finite and nonnegative")
        probability = 1.0
        for point, value in zip(self.time_points, self.survival_probabilities, strict=True):
            if point >= time:
                break
            probability = value
        return probability


class TrainingFollowUp(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    row_id: str = Field(min_length=1)
    origin: datetime
    observed_end: datetime
    event_observed: bool

    @field_validator("origin", "observed_end")
    @classmethod
    def utc_time(cls, value: datetime) -> datetime:
        return require_utc(value)

    def duration(self, time_unit: str) -> float:
        seconds=(self.observed_end-self.origin).total_seconds()
        if seconds < 0:
            raise ValueError("training follow-up end precedes its origin")
        scale={"days":86400,"months":86400*365.25/12,"seasons":86400*365.25}.get(time_unit)
        if scale is None: raise ValueError("unsupported follow-up time unit")
        return seconds/scale


def fit_training_censoring(rows: Sequence[TrainingFollowUp], *, fold_id: str, horizon: float,
                           time_unit: str, fit_cutoff: datetime) -> TrainingCensoringEstimate:
    """Fit the censoring Kaplan–Meier curve from actual training follow-up rows."""
    if not rows or len({row.row_id for row in rows}) != len(rows):
        raise ValueError("training censoring rows must be nonempty with unique IDs")
    durations=[row.duration(time_unit) for row in rows]
    ordered_times = sorted(set(durations))
    survival = 1.0; probabilities=[]
    for time in ordered_times:
        at_risk = sum(duration >= time for duration in durations)
        censored = sum(duration == time and not row.event_observed for row,duration in zip(rows,durations,strict=True))
        survival *= 1 - censored / at_risk
        probabilities.append(survival)
    import hashlib
    population = hashlib.sha256("\n".join(row.row_id for row in rows).encode()).hexdigest()
    return TrainingCensoringEstimate(time_points=tuple(ordered_times),survival_probabilities=tuple(probabilities),
        training_population_sha256=population,fold_id=fold_id,horizon=horizon,time_unit=time_unit,
        fit_cutoff=fit_cutoff,maximum_follow_up=max(durations))


def _paired(actual: Sequence[float], predicted: Sequence[float]) -> None:
    if not actual or len(actual) != len(predicted):
        raise ValueError("actual and predicted must be nonempty and equally sized")
    if not all(math.isfinite(float(x)) for x in (*actual, *predicted)):
        raise ValueError("scores require finite values")


def mean_absolute_error(actual: Sequence[float], predicted: Sequence[float]) -> float:
    _paired(actual, predicted)
    return math.fsum(abs(float(a) - float(p)) for a, p in zip(actual, predicted, strict=True)) / len(actual)


def bias(actual: Sequence[float], predicted: Sequence[float]) -> float:
    _paired(actual, predicted)
    return math.fsum(float(p) - float(a) for a, p in zip(actual, predicted, strict=True)) / len(actual)


def brier_score(actual: Sequence[int], probability: Sequence[float]) -> float:
    _paired(actual, probability)
    if any(y not in (0, 1) for y in actual) or any(not 0 <= p <= 1 for p in probability):
        raise ValueError("Brier score requires binary outcomes and probabilities in [0,1]")
    return math.fsum((p - y) ** 2 for y, p in zip(actual, probability, strict=True)) / len(actual)


def log_loss(actual: Sequence[int], probability: Sequence[float]) -> float:
    _paired(actual, probability)
    if any(y not in (0, 1) for y in actual) or any(not 0 <= p <= 1 for p in probability):
        raise ValueError("log loss requires binary outcomes and probabilities in [0,1]")
    terms = []
    for y, p in zip(actual, probability, strict=True):
        if (y == 1 and p == 0) or (y == 0 and p == 1):
            return math.inf
        terms.append(-(math.log(p) if y else math.log1p(-p)))
    return math.fsum(terms) / len(terms)


def weighted_absolute_error(actual: Sequence[float], predicted: Sequence[float], weights: Sequence[float]) -> float:
    _paired(actual, predicted)
    if len(weights) != len(actual) or any(w < 0 or not math.isfinite(w) for w in weights):
        raise ValueError("weights must be finite, nonnegative, and aligned")
    total = math.fsum(weights)
    if total <= 0:
        raise ValueError("weighted score requires positive total exposure")
    return math.fsum(w * abs(a - p) for a, p, w in zip(actual, predicted, weights, strict=True)) / total


def interval_coverage(actual: Sequence[float], lower: Sequence[float], upper: Sequence[float]) -> tuple[float, float]:
    _paired(actual, lower)
    _paired(actual, upper)
    if any(lo > hi for lo, hi in zip(lower, upper, strict=True)):
        raise ValueError("interval lower bound exceeds upper bound")
    coverage = math.fsum(lo <= y <= hi for y, lo, hi in zip(actual, lower, upper, strict=True)) / len(actual)
    width = math.fsum(hi - lo for lo, hi in zip(lower, upper, strict=True)) / len(actual)
    return coverage, width


def empirical_crps(actual: Sequence[float], samples: Sequence[Sequence[float]]) -> float:
    """CRPS for equally weighted empirical predictive samples.

    Uses E|X-y| - .5 E|X-X'|, including every ordered sample pair.
    """
    if not actual or len(actual) != len(samples):
        raise ValueError("actual and sample distributions must be nonempty and aligned")
    row_scores: list[float] = []
    for y, draws in zip(actual, samples, strict=True):
        if not draws or not math.isfinite(y) or any(not math.isfinite(x) for x in draws):
            raise ValueError("CRPS requires finite outcomes and nonempty finite samples")
        first = math.fsum(abs(x - y) for x in draws) / len(draws)
        second = math.fsum(abs(x - z) for x in draws for z in draws) / (2 * len(draws) ** 2)
        row_scores.append(first - second)
    return math.fsum(row_scores) / len(row_scores)


def ipcw_brier_score(
    event_times: Sequence[float], event_observed: Sequence[bool], survival_probability: Sequence[float],
    *, horizon: float, censoring: TrainingCensoringEstimate,
) -> float:
    """Single-horizon IPCW survival Brier score.

    ``censor_survival`` must be estimated only from training follow-up and supplied
    at each subject's event time (for events) or at the horizon (for survivors).
    """
    n = len(event_times)
    if not n or len(event_observed) != n or len(survival_probability) != n:
        raise ValueError("survival inputs must be nonempty and aligned")
    if not math.isfinite(horizon) or horizon < 0:
        raise ValueError("horizon must be finite and nonnegative")
    if horizon != censoring.horizon:
        raise ValueError("score horizon differs from training censoring provenance")
    if horizon > censoring.maximum_follow_up:
        raise ValueError("horizon exceeds training censoring support")
    total = 0.0
    for time, observed, probability in zip(event_times, event_observed, survival_probability, strict=True):
        if not math.isfinite(time) or not math.isfinite(probability) or time < 0 or not 0 <= probability <= 1:
            raise ValueError("invalid survival probability, time, or censoring weight")
        if observed and time < horizon:
            censor = censoring.probability_before(time)
            if censor <= 0:
                raise ValueError("training censoring support is zero at required event lookup")
            total += probability**2 / censor
        elif time >= horizon:
            censor = censoring.probability_before(horizon)
            if censor <= 0:
                raise ValueError("training censoring support is zero at required horizon lookup")
            total += (1 - probability) ** 2 / censor
        # Censored before the horizon contributes zero under IPCW, never a fake non-event.
    return total / n
