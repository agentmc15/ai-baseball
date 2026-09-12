"""Typed, versioned preregistration and evaluation artifact contracts."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from baseball_core.contracts import require_utc


class TargetFamily(StrEnum):
    COUNT = "count"
    RATE = "rate"
    ARRIVAL = "arrival"
    SURVIVAL = "survival"
    GAME = "game"
    CAREER = "career"


class VintageClass(StrEnum):
    STRICT_AS_ISSUED = "strict_as_issued"
    RETROSPECTIVE = "retrospective"


class PopulationRegime(StrEnum):
    RETURNING_PLAYER = "returning_player"
    PLAYER_DISJOINT = "player_disjoint"
    ORGANIZATION_HOLDOUT = "organization_holdout"


class EvaluationDecision(StrEnum):
    WINNER = "winner"
    TIE = "tie"
    LOSS = "loss"
    INSUFFICIENT_SUPPORT = "insufficient_support"


class DataPrerequisite(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    dataset: str = Field(min_length=1)
    requested_start_season: int = Field(ge=1800, le=2200)
    requested_end_season: int = Field(ge=1800, le=2200)
    universal_organizations: bool = True
    required_grain: str = Field(min_length=1)
    owner_task: Literal["T18", "T28", "T29", "T34", "T46"]
    readiness_manifest_required: bool = True

    @model_validator(mode="after")
    def ordered(self) -> "DataPrerequisite":
        if self.requested_end_season < self.requested_start_season:
            raise ValueError("prerequisite season window is reversed")
        return self


class TemporalFold(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    fold_id: str = Field(min_length=1)
    train_start: datetime
    train_end: datetime
    validation_start: datetime
    validation_end: datetime
    fit_cutoff: datetime
    final_holdout: bool = False
    tuning_permitted: bool = True

    @field_validator("train_start", "train_end", "validation_start", "validation_end", "fit_cutoff")
    @classmethod
    def utc(cls, value: datetime) -> datetime:
        return require_utc(value)

    @model_validator(mode="after")
    def chronology(self) -> "TemporalFold":
        if not self.train_start <= self.train_end < self.validation_start <= self.validation_end:
            raise ValueError("fold must have non-overlapping chronological train and validation windows")
        if self.fit_cutoff < self.train_end or self.fit_cutoff >= self.validation_start:
            raise ValueError("fit_cutoff must follow training and precede validation")
        if self.final_holdout and self.tuning_permitted:
            raise ValueError("tuning is prohibited on a final holdout")
        return self


class MetricRule(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    name: str
    direction: Literal["lower", "higher"] = "lower"
    practical_margin: float = Field(ge=0)
    confidence_level: float = Field(gt=0.5, lt=1)


class CalibrationRule(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    absolute_tolerance: float = Field(ge=0, le=1)
    minimum_bin_size: int = Field(ge=1)
    nominal_intervals: tuple[int, ...] = (50, 80, 95)
    probability_bins: Literal[10] = 10
    confidence_level: Literal[0.95] = 0.95

    @field_validator("nominal_intervals")
    @classmethod
    def bands(cls, value: tuple[int, ...]) -> tuple[int, ...]:
        if value != (50, 80, 95):
            raise ValueError("interval bands are frozen at 50/80/95")
        return value


class TargetWindow(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    horizon: str = Field(min_length=1)
    model_fit_cutoff: datetime
    issue_cutoff: datetime
    target_start: datetime
    target_end: datetime
    mature_at: datetime
    cutoff_semantics: str = "fixed UTC issuance cutoff"
    score_horizon: float | None = Field(default=None, gt=0)
    score_time_unit: Literal["days", "months", "seasons"] | None = None

    @field_validator("model_fit_cutoff", "issue_cutoff", "target_start", "target_end", "mature_at")
    @classmethod
    def utc(cls, value: datetime) -> datetime:
        return require_utc(value)

    @model_validator(mode="after")
    def chronology(self) -> "TargetWindow":
        if not self.model_fit_cutoff <= self.issue_cutoff < self.target_start <= self.target_end <= self.mature_at:
            raise ValueError("target window has invalid issue/target/maturity chronology")
        if (self.score_horizon is None) != (self.score_time_unit is None):
            raise ValueError("score horizon and time unit must be declared together")
        return self


class EvaluationSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    spec_id: str = Field(min_length=1)
    target_family: TargetFamily
    target: str = Field(min_length=1)
    horizon: str = Field(min_length=1)
    vintage: VintageClass
    regime: PopulationRegime
    supported: bool
    readiness_state: Literal["ready", "pending_prerequisite"]
    unsupported_reason: str | None = None
    minimum_support: int = Field(ge=1)
    cluster_unit: Literal["player", "game", "season", "organization"]
    bootstrap_replicates: int = Field(ge=100)
    minimum_independent_clusters: int = Field(default=30, ge=2)
    metrics: tuple[MetricRule, ...]
    calibration: CalibrationRule
    folds: tuple[TemporalFold, ...]
    target_windows: tuple[TargetWindow, ...]
    prerequisites: tuple[DataPrerequisite, ...] = ()
    subgroup_fields: tuple[str, ...] = ("age", "level", "era", "handedness", "role", "workload", "tracking_available")

    @model_validator(mode="after")
    def complete(self) -> "EvaluationSpec":
        if not self.metrics:
            raise ValueError("at least one metric is required")
        if not self.folds:
            raise ValueError("at least one temporal fold is required")
        if len(self.target_windows) != 1 or self.target_windows[0].horizon != self.horizon:
            raise ValueError("each evaluation spec must bind exactly one concrete horizon")
        if len(self.folds) != 2:
            raise ValueError("each evaluation spec requires exactly one development and one final fold")
        finals = [fold for fold in self.folds if fold.final_holdout]
        if len(finals) != 1:
            raise ValueError("exactly one final eligible holdout is required")
        developments = [fold for fold in self.folds if not fold.final_holdout]
        if len(developments) != 1 or not developments[0].tuning_permitted:
            raise ValueError("exactly one tuning development fold must precede the untouched final holdout")
        final_fit = min(fold.fit_cutoff for fold in finals)
        if any(fold.validation_end > final_fit for fold in self.folds if not fold.final_holdout):
            raise ValueError("development outcomes must be complete by the final fit cutoff")
        if self.supported and self.unsupported_reason:
            raise ValueError("supported horizons cannot have an unsupported reason")
        if not self.supported and not self.unsupported_reason:
            raise ValueError("unsupported horizons require an explicit reason")
        if not self.supported and not self.prerequisites:
            raise ValueError("unsupported horizons require acquisition prerequisites")
        if self.supported != (self.readiness_state == "ready"):
            raise ValueError("supported and readiness_state disagree")
        window = self.target_windows[0]
        final = finals[0]
        if final.fit_cutoff != window.model_fit_cutoff:
            raise ValueError("final fold fit cutoff must equal the concrete horizon model-fit cutoff")
        if not final.validation_start <= window.target_start <= window.target_end <= final.validation_end:
            raise ValueError("concrete target window must be contained by its final fold")
        if self.target_family is TargetFamily.SURVIVAL and window.score_horizon is None:
            raise ValueError("survival specs require a typed score horizon")
        return self


class Preregistration(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    preregistration_id: str
    frozen_at: datetime
    source_evidence: tuple[str, ...]
    specs: tuple[EvaluationSpec, ...]

    @field_validator("frozen_at")
    @classmethod
    def utc(cls, value: datetime) -> datetime:
        return require_utc(value)

    @model_validator(mode="after")
    def unique_specs(self) -> "Preregistration":
        ids = [spec.spec_id for spec in self.specs]
        if not ids or len(ids) != len(set(ids)):
            raise ValueError("preregistration needs unique, nonempty specs")
        return self


class MetricResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    name: str
    baseline: float | Literal["positive_infinity"]
    challenger: float | Literal["positive_infinity"]
    paired_difference: float
    confidence_low: float
    confidence_high: float

    @model_validator(mode="after")
    def numeric_evidence(self) -> "MetricResult":
        for name in ("paired_difference", "confidence_low", "confidence_high"):
            if not __import__("math").isfinite(getattr(self, name)):
                raise ValueError(f"{name} must be finite")
        for name in ("baseline", "challenger"):
            value = getattr(self, name)
            if isinstance(value, float) and not __import__("math").isfinite(value):
                raise ValueError(f"{name} must be finite or positive_infinity")
        if self.confidence_low > self.confidence_high or not self.confidence_low <= self.paired_difference <= self.confidence_high:
            raise ValueError("metric point difference must lie in an ordered confidence interval")
        return self


class CategoryResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    support: int = Field(ge=1)
    outcome: Literal["pass", "regression", "insufficient_support"]
    baseline_score: float
    challenger_score: float


class SubgroupResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    support: int = Field(ge=0)
    minimum_support: int = Field(ge=1)
    outcome: Literal["pass", "regression", "insufficient_support"]
    categories: dict[str, CategoryResult] = Field(default_factory=dict)

    @model_validator(mode="after")
    def support_matches(self) -> "SubgroupResult":
        if (self.support < self.minimum_support) != (self.outcome == "insufficient_support"):
            raise ValueError("subgroup support and outcome disagree")
        if self.categories and self.support != min(category.support for category in self.categories.values()):
            raise ValueError("subgroup support must equal the sparsest category")
        return self


class IntervalDiagnostic(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    nominal: int
    baseline_coverage: float = Field(ge=0, le=1)
    challenger_coverage: float = Field(ge=0, le=1)
    baseline_width: float = Field(ge=0)
    challenger_width: float = Field(ge=0)
    predicted_interval_mass: float = Field(ge=0, le=1)
    support: int = Field(ge=1)
    independent_clusters: int = Field(ge=1)
    challenger_coverage_interval: tuple[float, float] | None
    challenger_width_interval: tuple[float, float] | None
    predicted_interval_mass_interval: tuple[float, float] | None


class ReadinessEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    preregistration_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    manifest_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    verified: bool
    ready_spec_ids: tuple[str, ...]
    observed_row_counts: dict[str, int]

    @model_validator(mode="after")
    def complete(self) -> "ReadinessEvidence":
        if not self.verified or not self.ready_spec_ids:
            raise ValueError("readiness evidence must be independently verified and nonempty")
        if any(self.observed_row_counts.get(spec_id, 0) <= 0 for spec_id in self.ready_spec_ids):
            raise ValueError("each ready spec requires a positive observed cohort")
        return self


class CohortReadinessManifest(BaseModel):
    """Byte-frozen T18/T34 cohort evidence consumed by the release loader."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    preregistration_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    observed_row_counts: dict[str, int]
    training_rows_sha256: dict[str, str]
    evaluation_rows_sha256: dict[str, str]
    training_follow_up_sha256: dict[str, str] = Field(default_factory=dict)
    source_snapshot_sha256: dict[str, str]

    @field_validator("observed_row_counts")
    @classmethod
    def positive_counts(cls, value: dict[str, int]) -> dict[str, int]:
        if not value or any(isinstance(count, bool) or count <= 0 for count in value.values()):
            raise ValueError("cohort manifest requires positive observed row counts")
        return value

    @model_validator(mode="after")
    def bound_rows(self) -> "CohortReadinessManifest":
        keys=set(self.observed_row_counts)
        if set(self.training_rows_sha256)!=keys or set(self.evaluation_rows_sha256)!=keys or set(self.source_snapshot_sha256)!=keys:
            raise ValueError("cohort row hashes must cover every and only observed spec")
        if not set(self.training_follow_up_sha256)<=keys:
            raise ValueError("training follow-up hashes reference an unknown spec")
        if any(len(value)!=64 or any(c not in "0123456789abcdef" for c in value)
               for value in (*self.training_rows_sha256.values(),*self.evaluation_rows_sha256.values(),
                             *self.training_follow_up_sha256.values(),*self.source_snapshot_sha256.values())):
            raise ValueError("cohort row hashes must be SHA-256 digests")
        return self


class EvaluationArtifact(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    evaluation_id: str
    spec_id: str
    preregistration_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    cohort_id: str
    cohort_size: int = Field(ge=1)
    baseline_model_id: str
    challenger_model_id: str
    population_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    baseline_row_ids: tuple[str, ...]
    challenger_row_ids: tuple[str, ...]
    fold_id: str
    horizon: str
    readiness_manifest_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    evaluation_input_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    fit_cutoff: datetime
    evaluated_at: datetime
    final_holdout_accessed: bool
    tuning_after_holdout: bool = False
    metrics: tuple[MetricResult, ...]
    decision: EvaluationDecision
    reason: str
    cluster_unit: Literal["player", "game", "season", "organization"]
    calibration_ok: bool
    calibration_evidence: dict[str, Any] = Field(default_factory=dict)
    subgroup_results: dict[str, SubgroupResult]
    interval_diagnostics: tuple[IntervalDiagnostic, ...] = ()

    @field_validator("fit_cutoff", "evaluated_at")
    @classmethod
    def utc(cls, value: datetime) -> datetime:
        return require_utc(value)

    @model_validator(mode="after")
    def no_holdout_tuning(self) -> "EvaluationArtifact":
        if self.tuning_after_holdout:
            raise ValueError("final holdout cannot be used for tuning")
        if not self.final_holdout_accessed:
            raise ValueError("release evaluation must access the frozen final holdout")
        if not self.baseline_row_ids or self.baseline_row_ids != self.challenger_row_ids:
            raise ValueError("baseline and challenger must use the same nonempty ordered population")
        if len(set(self.baseline_row_ids)) != len(self.baseline_row_ids) or len(self.baseline_row_ids) != self.cohort_size:
            raise ValueError("cohort size and unique paired row IDs disagree")
        expected_fingerprint = hashlib.sha256("\n".join(self.baseline_row_ids).encode()).hexdigest()
        if self.population_fingerprint != expected_fingerprint:
            raise ValueError("population fingerprint does not match paired row IDs")
        if not self.subgroup_results:
            raise ValueError("required subgroup evidence cannot be empty")
        if not self.metrics:
            raise ValueError("evaluation artifact requires metric results")
        if not self.calibration_evidence:
            raise ValueError("evaluation artifact requires derived calibration evidence")
        return self

    def validate_against(self, preregistration: Preregistration, readiness: ReadinessEvidence) -> None:
        if self.population_fingerprint != hashlib.sha256("\n".join(self.baseline_row_ids).encode()).hexdigest():
            raise ValueError("population fingerprint does not match paired row IDs")
        if self.preregistration_sha256 != preregistration_sha256(preregistration):
            raise ValueError("evaluation artifact does not bind the loaded frozen preregistration")
        try:
            spec = next(item for item in preregistration.specs if item.spec_id == self.spec_id)
        except StopIteration as exc:
            raise ValueError("evaluation artifact references an unknown spec") from exc
        if readiness.preregistration_sha256 != self.preregistration_sha256 or readiness.manifest_sha256 != self.readiness_manifest_sha256:
            raise ValueError("readiness evidence is not bound to this preregistration/artifact")
        if self.spec_id not in readiness.ready_spec_ids or readiness.observed_row_counts.get(self.spec_id) != self.cohort_size:
            raise ValueError("spec cohort is not ready with the evaluated support")
        if self.fold_id not in {fold.fold_id for fold in spec.folds if fold.final_holdout}:
            raise ValueError("artifact does not use the frozen final holdout")
        try:
            window = next(item for item in spec.target_windows if item.horizon == self.horizon)
        except StopIteration as exc:
            raise ValueError("artifact references an unsupported horizon") from exc
        if self.fit_cutoff != window.model_fit_cutoff:
            raise ValueError("artifact fit cutoff differs from the frozen horizon model-fit cutoff")
        if self.evaluated_at < window.mature_at:
            raise ValueError("artifact predates the frozen label maturity time")
        final_fold = next(fold for fold in spec.folds if fold.fold_id == self.fold_id)
        if final_fold.fit_cutoff != window.model_fit_cutoff:
            raise ValueError("selected horizon fold fit cutoff differs from model-fit cutoff")
        if not final_fold.validation_start <= window.target_start <= window.target_end <= final_fold.validation_end:
            raise ValueError("horizon target window is outside the frozen holdout")
        if self.cluster_unit != spec.cluster_unit:
            raise ValueError("evaluation cluster unit differs from preregistration")
        if spec.target_family in {TargetFamily.COUNT, TargetFamily.RATE, TargetFamily.CAREER}:
            if {item.nominal for item in self.interval_diagnostics} != set(spec.calibration.nominal_intervals):
                raise ValueError("continuous artifact lacks frozen interval diagnostics")
        elif self.interval_diagnostics:
            raise ValueError("binary/survival artifacts must not fabricate interval bands")
        if self.cohort_size < spec.minimum_support and self.decision is not EvaluationDecision.INSUFFICIENT_SUPPORT:
            raise ValueError("under-supported cohort must be insufficient_support")
        if set(self.subgroup_results) != set(spec.subgroup_fields):
            raise ValueError("artifact must report every preregistered subgroup field")
        if any(not result.categories for result in self.subgroup_results.values()):
            raise ValueError("artifact must retain per-category subgroup evidence")
        outcomes = {result.outcome for result in self.subgroup_results.values()}
        if (not self.calibration_ok or "regression" in outcomes or "insufficient_support" in outcomes) and self.decision is EvaluationDecision.WINNER:
            raise ValueError("winner conflicts with calibration or subgroup evidence")
        if {metric.name for metric in self.metrics} != {rule.name for rule in spec.metrics}:
            raise ValueError("artifact metrics differ from frozen preregistration")
        rules = {rule.name: rule for rule in spec.metrics}
        for metric in self.metrics:
            if isinstance(metric.baseline, str) or isinstance(metric.challenger, str):
                if self.decision is EvaluationDecision.WINNER:
                    raise ValueError("infinite comparison cannot certify a winner")
                continue
            expected = metric.baseline - metric.challenger if rules[metric.name].direction == "lower" else metric.challenger - metric.baseline
            if abs(metric.paired_difference - expected) > 1e-12:
                raise ValueError("paired difference conflicts with metric values/direction")
        if (self.cohort_size < spec.minimum_support or "insufficient_support" in outcomes
                or self.calibration_evidence.get("status") == "insufficient_support"):
            expected_decision = EvaluationDecision.INSUFFICIENT_SUPPORT
        elif not self.calibration_ok or "regression" in outcomes:
            expected_decision = EvaluationDecision.LOSS
        elif all(m.confidence_low > rules[m.name].practical_margin for m in self.metrics):
            expected_decision = EvaluationDecision.WINNER
        elif any(m.confidence_high < -rules[m.name].practical_margin for m in self.metrics):
            expected_decision = EvaluationDecision.LOSS
        else:
            expected_decision = EvaluationDecision.TIE
        if self.decision is not expected_decision:
            raise ValueError("decision was not derived from frozen promotion evidence")


def canonical_json(value: BaseModel | dict[str, Any]) -> bytes:
    payload = value.model_dump(mode="json") if isinstance(value, BaseModel) else value
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()


def preregistration_sha256(value: Preregistration) -> str:
    return hashlib.sha256(canonical_json(value)).hexdigest()


def load_preregistration(path: str | Path) -> Preregistration:
    return Preregistration.model_validate_json(Path(path).read_text(encoding="utf-8"))


def load_release_evaluation(
    artifact_path: str | Path,
    *,
    preregistration_path: str | Path,
    readiness_path: str | Path,
    cohort_manifest_path: str | Path,
    evaluation_input_path: str | Path,
) -> EvaluationArtifact:
    """Only supported public release loader; binds all three frozen artifacts."""
    preregistration = load_preregistration(preregistration_path)
    readiness = ReadinessEvidence.model_validate_json(Path(readiness_path).read_text(encoding="utf-8"))
    manifest_digest = hashlib.sha256(Path(cohort_manifest_path).read_bytes()).hexdigest()
    if manifest_digest != readiness.manifest_sha256:
        raise ValueError("readiness evidence does not match the cohort manifest bytes")
    artifact = EvaluationArtifact.model_validate_json(Path(artifact_path).read_text(encoding="utf-8"))
    cohort = CohortReadinessManifest.model_validate_json(Path(cohort_manifest_path).read_text(encoding="utf-8"))
    if (cohort.preregistration_sha256 != preregistration_sha256(preregistration)
            or cohort.observed_row_counts != readiness.observed_row_counts):
        raise ValueError("cohort manifest is not bound to the frozen preregistration/readiness evidence")
    input_bytes = Path(evaluation_input_path).read_bytes()
    if hashlib.sha256(input_bytes).hexdigest() != artifact.evaluation_input_sha256:
        raise ValueError("evaluation replay inputs do not match artifact")
    artifact.validate_against(preregistration, readiness)
    from .runner import ObservedOutcome, PairedPrediction, build_paired_evaluation
    from .splits import EvaluationRow
    from .scores import TrainingFollowUp
    replay = json.loads(input_bytes)
    context = replay.get("context")
    if not isinstance(context, dict):
        raise ValueError("evaluation replay inputs require bound evaluation context")
    rebuilt = build_paired_evaluation(preregistration=preregistration, readiness=readiness,
        spec_id=context["spec_id"], horizon=context["horizon"], fold_id=context["fold_id"],
        train_rows=[EvaluationRow.model_validate(x) for x in replay["train_rows"]],
        evaluation_rows=[EvaluationRow.model_validate(x) for x in replay["evaluation_rows"]],
        outcomes=[ObservedOutcome.model_validate(x) for x in replay["outcomes"]],
        predictions=[PairedPrediction.model_validate(x) for x in replay["predictions"]],
        baseline_model_id=context["baseline_model_id"], challenger_model_id=context["challenger_model_id"],
        evaluated_at=datetime.fromisoformat(context["evaluated_at"]),
        cohort_manifest=cohort,
        training_follow_up=[TrainingFollowUp.model_validate(x) for x in replay["training_follow_up"]])
    if rebuilt != artifact:
        raise ValueError("evaluation artifact does not reproduce from bound inputs")
    return artifact
