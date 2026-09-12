"""Leakage-safe cohort checks for preregistered temporal folds."""

from __future__ import annotations

from datetime import datetime
from typing import Iterable

from pydantic import BaseModel, ConfigDict, field_validator

from baseball_core.contracts import AvailabilityProvenance, require_utc
from .evaluation import PopulationRegime, TemporalFold, VintageClass


class EvaluationRow(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    row_id: str
    person_id: str
    organization_id: str
    game_id: str | None = None
    feature_cutoff: datetime
    target_start: datetime
    target_end: datetime
    follow_up_complete_through: datetime | None
    available_at: datetime | None
    availability_provenance: AvailabilityProvenance
    scheduled_first_pitch: datetime | None = None
    confirmed_lineup_published_at: datetime | None = None

    @field_validator("feature_cutoff", "target_start", "target_end", "follow_up_complete_through", "available_at",
                     "scheduled_first_pitch", "confirmed_lineup_published_at")
    @classmethod
    def utc(cls, value: datetime | None) -> datetime | None:
        return None if value is None else require_utc(value)

    @field_validator("target_end")
    @classmethod
    def target_end_exists(cls, value: datetime) -> datetime:
        return value

    def validate_chronology(self) -> None:
        if not self.feature_cutoff < self.target_start <= self.target_end:
            raise ValueError("row must have feature_cutoff < target_start <= target_end")
        if self.follow_up_complete_through is not None and self.follow_up_complete_through < self.target_end:
            raise ValueError("follow-up cannot claim maturity before target end")
        if (self.confirmed_lineup_published_at is not None and self.scheduled_first_pitch is not None
                and self.confirmed_lineup_published_at >= self.scheduled_first_pitch):
            raise ValueError("confirmed lineup publication must precede scheduled first pitch")


def validate_fold_rows(
    train_rows: Iterable[EvaluationRow],
    evaluation_rows: Iterable[EvaluationRow],
    *,
    fold: TemporalFold,
    vintage: VintageClass,
    regime: PopulationRegime,
) -> tuple[tuple[EvaluationRow, ...], tuple[EvaluationRow, ...]]:
    train, evaluate = tuple(train_rows), tuple(evaluation_rows)
    if not train or not evaluate:
        raise ValueError("evaluation cohorts must be nonempty")
    if len({r.row_id for r in train + evaluate}) != len(train) + len(evaluate):
        raise ValueError("duplicate or overlapping evaluation rows")
    for row in train:
        row.validate_chronology()
        if row.target_start < fold.train_start or row.target_end > fold.train_end:
            raise ValueError("training label lies outside the frozen training window")
        if row.feature_cutoff > fold.fit_cutoff or row.feature_cutoff >= row.target_start:
            raise ValueError("training features must precede target and fit cutoff")
        if row.target_start <= fold.fit_cutoff < row.target_end:
            raise ValueError("training label overlaps the fit cutoff")
        if row.target_end > fold.fit_cutoff or row.follow_up_complete_through is None or row.follow_up_complete_through < row.target_end:
            raise ValueError("training label is immature at fit cutoff")
        if vintage is VintageClass.STRICT_AS_ISSUED:
            if row.availability_provenance is not AvailabilityProvenance.EXACT_SOURCE_TIME:
                raise ValueError("strict as-issued training rows require exact source availability")
            if row.available_at is None or row.available_at > row.feature_cutoff:
                raise ValueError("future, unknown, or fabricated training available_at")
    for row in evaluate:
        row.validate_chronology()
        if not fold.validation_start <= row.target_start <= row.target_end <= fold.validation_end:
            raise ValueError("evaluation label lies outside the frozen holdout")
        if row.follow_up_complete_through is None or row.follow_up_complete_through < row.target_end:
            raise ValueError("evaluation label is immature")
        if row.feature_cutoff >= row.target_start:
            raise ValueError("features must precede the target")
        if vintage is VintageClass.STRICT_AS_ISSUED:
            if row.availability_provenance is not AvailabilityProvenance.EXACT_SOURCE_TIME:
                raise ValueError("strict as-issued rows require exact source availability")
            if row.available_at is None or row.available_at > row.feature_cutoff:
                raise ValueError("future, unknown, or fabricated available_at")
    train_players, eval_players = {r.person_id for r in train}, {r.person_id for r in evaluate}
    train_orgs, eval_orgs = {r.organization_id for r in train}, {r.organization_id for r in evaluate}
    if regime is PopulationRegime.PLAYER_DISJOINT and train_players & eval_players:
        raise ValueError("player-disjoint evaluation contains returning players")
    if regime is PopulationRegime.ORGANIZATION_HOLDOUT and train_orgs & eval_orgs:
        raise ValueError("organization holdout overlaps training organizations")
    return train, evaluate


def assert_identical_population(baseline_ids: Iterable[str], challenger_ids: Iterable[str]) -> str:
    baseline, challenger = tuple(baseline_ids), tuple(challenger_ids)
    if not baseline or not challenger:
        raise ValueError("paired comparison population cannot be empty")
    if len(baseline) != len(set(baseline)) or len(challenger) != len(set(challenger)):
        raise ValueError("paired comparison IDs must be unique")
    if baseline != challenger:
        raise ValueError("baseline and challenger populations/order must match exactly")
    import hashlib
    return hashlib.sha256("\n".join(baseline).encode()).hexdigest()
