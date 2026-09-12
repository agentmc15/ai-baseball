"""Common preregistered evaluation path over hand-specified paired predictions."""
from __future__ import annotations

import math
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Sequence

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .evaluation import (CategoryResult, CohortReadinessManifest, EvaluationArtifact, EvaluationDecision,
                         IntervalDiagnostic, MetricResult, Preregistration, ReadinessEvidence,
                         SubgroupResult, canonical_json, preregistration_sha256)
from .promotion import clustered_mean_difference_interval, clustered_metric_difference_interval
from .calibration import binary_calibration, interval_calibration, survival_horizon_calibration
from .scores import TrainingFollowUp, empirical_crps, fit_training_censoring
from .splits import EvaluationRow, validate_fold_rows


class ObservedOutcome(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    row_id: str
    actual: float
    exposure: float = Field(default=1, ge=0)
    subgroups: dict[str, str]
    event_time: float | None = None
    event_observed: bool | None = None

    @model_validator(mode="after")
    def finite(self) -> "ObservedOutcome":
        if not math.isfinite(self.actual) or not math.isfinite(self.exposure):
            raise ValueError("outcome values must be finite")
        if self.event_time is not None and (not math.isfinite(self.event_time) or self.event_time < 0):
            raise ValueError("event time must be finite and nonnegative")
        if (self.event_time is None) != (self.event_observed is None):
            raise ValueError("event time and observation flag must be supplied together")
        return self


class PairedPrediction(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    row_id: str
    baseline_point: float | None = None
    challenger_point: float | None = None
    baseline_samples: tuple[float, ...] = ()
    challenger_samples: tuple[float, ...] = ()

    @model_validator(mode="after")
    def finite(self) -> "PairedPrediction":
        values = [value for value in (self.baseline_point, self.challenger_point) if value is not None]
        values += list(self.baseline_samples) + list(self.challenger_samples)
        if any(not math.isfinite(value) for value in values):
            raise ValueError("predictions must be finite")
        return self


def evaluation_input_bytes(*, spec_id: str, horizon: str, fold_id: str,
                           train_rows: Sequence[EvaluationRow], evaluation_rows: Sequence[EvaluationRow],
                           outcomes: Sequence[ObservedOutcome], predictions: Sequence[PairedPrediction],
                           baseline_model_id: str, challenger_model_id: str, evaluated_at: datetime,
                           readiness_manifest_sha256: str,
                           training_follow_up: Sequence[TrainingFollowUp] = ()) -> bytes:
    """Canonical replay bytes persisted beside every evaluation artifact."""
    import json
    payload = {
        "context":{"spec_id":spec_id,"horizon":horizon,"fold_id":fold_id,
                   "baseline_model_id":baseline_model_id,"challenger_model_id":challenger_model_id,
                   "evaluated_at":evaluated_at.isoformat(),"readiness_manifest_sha256":readiness_manifest_sha256},
        "outcomes":[row.model_dump(mode="json") for row in outcomes],
        "predictions":[prediction.model_dump(mode="json") for prediction in predictions],
        "train_rows":[row.model_dump(mode="json") for row in train_rows],
        "evaluation_rows":[row.model_dump(mode="json") for row in evaluation_rows],
        "training_follow_up":[row.model_dump(mode="json") for row in training_follow_up],
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _row_loss(metric: str, y: float, point: float, samples: Sequence[float]) -> float:
    if metric in {"mae", "player_weighted_mae", "exposure_weighted_mae", "mae_by_horizon"}:
        return abs(point-y)
    if metric == "absolute_bias":
        return point-y
    if metric == "brier":
        return (point-y)**2
    if metric == "log_loss":
        if not 0 < point < 1:
            raise ValueError("release log-loss comparisons require probabilities strictly inside (0,1)")
        return -(math.log(point) if y == 1 else math.log1p(-point))
    if metric in {"empirical_crps", "empirical_crps_by_horizon"}:
        return empirical_crps([y], [samples])
    raise ValueError(f"metric requires a specialized typed evaluator: {metric}")


def build_paired_evaluation(
    *, preregistration: Preregistration, readiness: ReadinessEvidence, spec_id: str,
    horizon: str, fold_id: str, train_rows: Sequence[EvaluationRow], evaluation_rows: Sequence[EvaluationRow],
    outcomes: Sequence[ObservedOutcome], predictions: Sequence[PairedPrediction],
    baseline_model_id: str, challenger_model_id: str, evaluated_at: datetime,
    cohort_manifest: CohortReadinessManifest,
    training_follow_up: Sequence[TrainingFollowUp] = (),
) -> EvaluationArtifact:
    """Compute scores, uncertainty, subgroup gates and decision from validated rows."""
    try: spec = next(s for s in preregistration.specs if s.spec_id == spec_id)
    except StopIteration as exc: raise ValueError("unknown evaluation spec") from exc
    if readiness.preregistration_sha256 != preregistration_sha256(preregistration) or spec_id not in readiness.ready_spec_ids:
        raise ValueError("verified readiness does not unlock this frozen spec")
    if horizon != spec.horizon:
        raise ValueError("requested horizon does not exactly match the evaluation spec")
    final_fold = next((fold for fold in spec.folds if fold.fold_id == fold_id and fold.final_holdout), None)
    if final_fold is None:
        raise ValueError("requested fold is not the spec's exact final holdout")
    window = spec.target_windows[0]
    train_rows,evaluation_rows=validate_fold_rows(train_rows,evaluation_rows,fold=final_fold,
        vintage=spec.vintage,regime=spec.regime)
    if spec.target_family.value != "game":
        def shape(value): return (value.month,value.day,value.hour,value.minute,value.second,value.microsecond)
        span=window.target_end.year-window.target_start.year
        if any(shape(row.target_start) != shape(window.target_start)
               or shape(row.target_end) != shape(window.target_end)
               or row.target_end.year-row.target_start.year != span for row in train_rows):
            raise ValueError("training rows do not match the frozen target-window shape")
        if any(row.target_start != window.target_start or row.target_end != window.target_end
               or row.feature_cutoff > window.issue_cutoff
               or row.follow_up_complete_through is None or row.follow_up_complete_through < window.mature_at
               for row in evaluation_rows):
            raise ValueError("evaluation rows do not match the frozen target window and issuance cutoff")
    else:
        def valid_game_row(row, *, holdout):
            if ((holdout and (row.target_start < window.target_start or row.target_end > window.target_end))
                    or row.scheduled_first_pitch is None
                    or not row.target_start <= row.scheduled_first_pitch <= row.target_end):
                return False
            if "24 hours before scheduled first pitch" in window.cutoff_semantics:
                return row.feature_cutoff == row.scheduled_first_pitch-timedelta(hours=24)
            if "confirmed-lineup publication instant" in window.cutoff_semantics:
                return (row.confirmed_lineup_published_at is not None
                        and row.feature_cutoff == row.confirmed_lineup_published_at)
            return False
        if any(not valid_game_row(row,holdout=True) for row in evaluation_rows) or any(not valid_game_row(row,holdout=False) for row in train_rows):
            raise ValueError("game rows do not match the frozen event-relative issuance rule")
    train_hash=__import__("hashlib").sha256(canonical_json([r.model_dump(mode="json") for r in train_rows])).hexdigest()
    eval_hash=__import__("hashlib").sha256(canonical_json([r.model_dump(mode="json") for r in evaluation_rows])).hexdigest()
    manifest_sha=__import__("hashlib").sha256(canonical_json(cohort_manifest)).hexdigest()
    if (manifest_sha != readiness.manifest_sha256 or cohort_manifest.preregistration_sha256 != preregistration_sha256(preregistration)
            or cohort_manifest.training_rows_sha256.get(spec_id) != train_hash
            or cohort_manifest.evaluation_rows_sha256.get(spec_id) != eval_hash):
        raise ValueError("cohort manifest does not bind validated training/evaluation rows")
    ids = tuple(row.row_id for row in outcomes)
    if not ids or len(ids) != len(set(ids)) or ids != tuple(p.row_id for p in predictions) or ids != tuple(r.row_id for r in evaluation_rows):
        raise ValueError("observed and paired prediction rows must match exactly")
    if readiness.observed_row_counts.get(spec_id) != len(ids):
        raise ValueError("readiness cohort count differs from evaluated rows")
    if any(set(row.subgroups) != set(spec.subgroup_fields) or any(not value for value in row.subgroups.values()) for row in outcomes):
        raise ValueError("every eligible row requires every subgroup category, using explicit unknown when needed")
    if spec.target_family.value in {"arrival", "game", "survival"}:
        if any(row.actual not in (0, 1) for row in outcomes if spec.target_family.value != "survival"):
            raise ValueError("binary families require zero/one outcomes")
        if any(point is None or not 0 <= point <= 1 for prediction in predictions
               for point in (prediction.baseline_point, prediction.challenger_point)):
            raise ValueError("probability predictions must lie in [0,1]")
    if spec.target_family.value == "survival":
        scale={"days":86400,"months":86400*365.25/12,"seasons":86400*365.25}[window.score_time_unit]
        for outcome,row in zip(outcomes,evaluation_rows,strict=True):
            observable=(row.target_end-row.target_start).total_seconds()/scale
            if outcome.event_time is None or outcome.event_time > observable + 1/86400:
                raise ValueError("survival event/censor time exceeds the validated observable interval")
    clusters=[]
    for row in evaluation_rows:
        cluster={"player":row.person_id,"game":row.game_id,"season":str(row.target_start.year),
                 "organization":row.organization_id}[spec.cluster_unit]
        if not cluster: raise ValueError("preregistered cluster identity is missing")
        clusters.append(cluster)
    if len(set(clusters)) < spec.minimum_independent_clusters:
        raise ValueError("cohort has insufficient independent clusters")
    censoring=None
    if spec.target_family.value == "survival":
        if tuple(row.row_id for row in training_follow_up) != tuple(row.row_id for row in train_rows):
            raise ValueError("survival training follow-up must exactly match validated training rows")
        for follow_up,row in zip(training_follow_up,train_rows,strict=True):
            if follow_up.origin != row.target_start or follow_up.observed_end > final_fold.fit_cutoff:
                raise ValueError("training censoring interval is not bound to the validated row and fit cutoff")
        follow_up_hash=__import__("hashlib").sha256(canonical_json([r.model_dump(mode="json") for r in training_follow_up])).hexdigest()
        if cohort_manifest.training_follow_up_sha256.get(spec_id) != follow_up_hash:
            raise ValueError("cohort manifest does not bind actual training censoring rows")
        censoring=fit_training_censoring(training_follow_up,fold_id=fold_id,horizon=window.score_horizon,
            time_unit=window.score_time_unit,fit_cutoff=final_fold.fit_cutoff)
    elif training_follow_up:
        raise ValueError("training censoring rows are only valid for survival evaluation")
    if evaluated_at < window.mature_at or any(row.follow_up_complete_through > evaluated_at for row in evaluation_rows):
        raise ValueError("evaluation cannot run before the frozen label maturity time")
    metric_results=[]
    primary_base: list[float] = []; primary_challenge: list[float] = []
    for rule in spec.metrics:
        base=[]; challenge=[]
        for index,(row,pred) in enumerate(zip(outcomes,predictions,strict=True)):
            if pred.baseline_point is None or pred.challenger_point is None:
                raise ValueError("registered metric requires paired point predictions")
            if rule.name == "ipcw_brier":
                if censoring is None or row.event_time is None or row.event_observed is None:
                    raise ValueError("survival rows require typed event and training-censoring evidence")
                if (censoring.fold_id != fold_id or censoring.fit_cutoff != final_fold.fit_cutoff
                        or censoring.horizon != window.score_horizon or censoring.time_unit != window.score_time_unit
                        or censoring.maximum_follow_up < censoring.horizon):
                    raise ValueError("training censoring evidence is not bound to the selected fold and typed horizon")
                if row.event_observed and row.event_time < censoring.horizon:
                    weight = censoring.probability_before(row.event_time)
                    if weight <= 0: raise ValueError("training censoring support is zero at required event lookup")
                    base.append(pred.baseline_point**2/weight); challenge.append(pred.challenger_point**2/weight)
                elif row.event_time >= censoring.horizon:
                    weight = censoring.probability_before(censoring.horizon)
                    if weight <= 0: raise ValueError("training censoring support is zero at required horizon lookup")
                    base.append((1-pred.baseline_point)**2/weight); challenge.append((1-pred.challenger_point)**2/weight)
                else: base.append(0.0); challenge.append(0.0)
            else:
                base.append(_row_loss(rule.name,row.actual,pred.baseline_point,pred.baseline_samples))
                challenge.append(_row_loss(rule.name,row.actual,pred.challenger_point,pred.challenger_samples))
        if rule.name == "absolute_bias":
            base_score=abs(math.fsum(base)/len(base)); challenge_score=abs(math.fsum(challenge)/len(challenge))
            point,lo,hi=clustered_metric_difference_interval([r.actual for r in outcomes],
                [p.baseline_point for p in predictions], [p.challenger_point for p in predictions], clusters,
                metric="absolute_bias",replicates=spec.bootstrap_replicates,confidence_level=rule.confidence_level)
        elif rule.name == "exposure_weighted_mae":
            weights=[row.exposure for row in outcomes]; total=math.fsum(weights)
            if total<=0: raise ValueError("rate evaluation requires positive total exposure")
            base_score=math.fsum(w*x for w,x in zip(weights,base,strict=True))/total
            challenge_score=math.fsum(w*x for w,x in zip(weights,challenge,strict=True))/total
            point,lo,hi=clustered_metric_difference_interval([r.actual for r in outcomes],
                [p.baseline_point for p in predictions], [p.challenger_point for p in predictions], clusters,
                metric="exposure_weighted_mae",weights=weights,replicates=spec.bootstrap_replicates,
                confidence_level=rule.confidence_level)
        else:
            base_score=math.fsum(base)/len(base); challenge_score=math.fsum(challenge)/len(challenge)
            point,lo,hi=clustered_mean_difference_interval(base,challenge,clusters,
                replicates=spec.bootstrap_replicates,confidence_level=rule.confidence_level)
        if not metric_results:
            primary_base, primary_challenge = list(base), list(challenge)
        metric_results.append(MetricResult(name=rule.name,baseline=base_score,challenger=challenge_score,
            paired_difference=point,confidence_low=lo,confidence_high=hi))
    binary_family=spec.target_family.value in {"arrival","game","survival"}
    calibration_ok = True
    calibration_evidence={"method":"not_applicable_to_point_score"}
    if binary_family and spec.target_family.value != "survival":
        calibration_evidence=binary_calibration([int(row.actual) for row in outcomes],
            [prediction.challenger_point for prediction in predictions],clusters,
            minimum_bin_size=spec.calibration.minimum_bin_size,minimum_clusters=spec.minimum_independent_clusters,
            tolerance=spec.calibration.absolute_tolerance,bins=spec.calibration.probability_bins,replicates=spec.bootstrap_replicates)
        calibration_ok=calibration_evidence["status"]=="pass"
    elif spec.target_family.value == "survival":
        calibration_evidence=survival_horizon_calibration([row.event_time for row in outcomes],
            [row.event_observed for row in outcomes],[prediction.challenger_point for prediction in predictions],clusters,
            horizon=censoring.horizon,
            event_weights=[1/censoring.probability_before(row.event_time)
                           if row.event_observed and row.event_time < censoring.horizon else 1 for row in outcomes],
            horizon_weights=[1/censoring.probability_before(censoring.horizon)
                             if row.event_time >= censoring.horizon else 1 for row in outcomes],
            minimum_bin_size=spec.calibration.minimum_bin_size,minimum_clusters=spec.minimum_independent_clusters,
            tolerance=spec.calibration.absolute_tolerance,bins=spec.calibration.probability_bins,replicates=spec.bootstrap_replicates)
        calibration_ok=calibration_evidence["status"]=="pass"
    subgroup_results={}
    for field in spec.subgroup_fields:
        present=[row for row in outcomes if row.subgroups.get(field)]
        counts=defaultdict(int)
        for row in present: counts[row.subgroups[field]]+=1
        support=min(counts.values()) if counts else 0
        category_results={}
        primary=spec.metrics[0]
        if support<spec.calibration.minimum_bin_size: outcome="insufficient_support"
        else:
            outcome="pass"
            for category in counts:
                indexes=[i for i,r in enumerate(outcomes) if r.subgroups.get(field)==category]
                if len(indexes)<spec.calibration.minimum_bin_size: outcome="insufficient_support"; break
                if primary.name == "absolute_bias":
                    base=abs(math.fsum(primary_base[i] for i in indexes)/len(indexes))
                    challenge=abs(math.fsum(primary_challenge[i] for i in indexes)/len(indexes))
                elif primary.name == "exposure_weighted_mae":
                    denominator=math.fsum(outcomes[i].exposure for i in indexes)
                    if denominator <= 0: outcome="insufficient_support"; break
                    base=math.fsum(outcomes[i].exposure*primary_base[i] for i in indexes)/denominator
                    challenge=math.fsum(outcomes[i].exposure*primary_challenge[i] for i in indexes)/denominator
                else:
                    base=math.fsum(primary_base[i] for i in indexes)/len(indexes)
                    challenge=math.fsum(primary_challenge[i] for i in indexes)/len(indexes)
                category_outcome="regression" if challenge-base>primary.practical_margin else "pass"
                category_results[category]=CategoryResult(support=len(indexes),outcome=category_outcome,
                    baseline_score=base,challenger_score=challenge)
                if category_outcome=="regression": outcome="regression"
            if any(len([i for i,r in enumerate(outcomes) if r.subgroups[field]==category])<spec.calibration.minimum_bin_size for category in counts):
                outcome="insufficient_support"
        if not category_results:
            for category,count in counts.items():
                indexes=[i for i,r in enumerate(outcomes) if r.subgroups[field]==category]
                base=math.fsum(primary_base[i] for i in indexes)/len(indexes); challenge=math.fsum(primary_challenge[i] for i in indexes)/len(indexes)
                category_results[category]=CategoryResult(support=count,outcome="insufficient_support",
                    baseline_score=base,challenger_score=challenge)
        subgroup_results[field]=SubgroupResult(support=support,minimum_support=spec.calibration.minimum_bin_size,
            outcome=outcome,categories=category_results)
    insufficient=len(outcomes)<spec.minimum_support or any(x.outcome=="insufficient_support" for x in subgroup_results.values())
    calibration_insufficient=calibration_evidence.get("status")=="insufficient_support"
    if insufficient or calibration_insufficient: decision=EvaluationDecision.INSUFFICIENT_SUPPORT
    elif not calibration_ok or any(x.outcome=="regression" for x in subgroup_results.values()): decision=EvaluationDecision.LOSS
    elif all(r.confidence_low > rule.practical_margin for r,rule in zip(metric_results,spec.metrics,strict=True)): decision=EvaluationDecision.WINNER
    elif any(r.confidence_high < -rule.practical_margin for r,rule in zip(metric_results,spec.metrics,strict=True)): decision=EvaluationDecision.LOSS
    else: decision=EvaluationDecision.TIE
    import hashlib
    import json
    interval_diagnostics=[]
    if spec.target_family.value in {"count","rate","career"}:
        baseline_calibration=interval_calibration([row.actual for row in outcomes],[p.baseline_samples for p in predictions],clusters,
            minimum_support=spec.minimum_support,minimum_clusters=spec.minimum_independent_clusters,
            tolerance=spec.calibration.absolute_tolerance,replicates=spec.bootstrap_replicates)
        calibration_evidence=interval_calibration([row.actual for row in outcomes],[p.challenger_samples for p in predictions],clusters,
            minimum_support=spec.minimum_support,minimum_clusters=spec.minimum_independent_clusters,
            tolerance=spec.calibration.absolute_tolerance,replicates=spec.bootstrap_replicates)
        calibration_ok=calibration_evidence["status"]=="pass"
        for base,challenge in zip(baseline_calibration["bands"],calibration_evidence["bands"],strict=True):
            interval_diagnostics.append(IntervalDiagnostic(nominal=int(challenge["nominal_coverage"]*100),
                baseline_coverage=base["observed_coverage"],challenger_coverage=challenge["observed_coverage"],
                baseline_width=base["mean_width"],challenger_width=challenge["mean_width"],support=challenge["rows"],
                predicted_interval_mass=challenge["predicted_interval_mass"],independent_clusters=challenge["clusters"],
                challenger_coverage_interval=challenge["observed_coverage_interval"],
                challenger_width_interval=challenge["mean_width_interval"],
                predicted_interval_mass_interval=challenge["predicted_interval_mass_interval"]))
    calibration_insufficient=calibration_evidence.get("status")=="insufficient_support"
    if insufficient or calibration_insufficient: decision=EvaluationDecision.INSUFFICIENT_SUPPORT
    elif not calibration_ok or any(x.outcome=="regression" for x in subgroup_results.values()): decision=EvaluationDecision.LOSS
    elif all(r.confidence_low > rule.practical_margin for r,rule in zip(metric_results,spec.metrics,strict=True)): decision=EvaluationDecision.WINNER
    elif any(r.confidence_high < -rule.practical_margin for r,rule in zip(metric_results,spec.metrics,strict=True)): decision=EvaluationDecision.LOSS
    else: decision=EvaluationDecision.TIE
    replay_bytes=evaluation_input_bytes(spec_id=spec_id,horizon=horizon,fold_id=fold_id,train_rows=train_rows,evaluation_rows=evaluation_rows,
        outcomes=outcomes,predictions=predictions,baseline_model_id=baseline_model_id,
        challenger_model_id=challenger_model_id,evaluated_at=evaluated_at,
        readiness_manifest_sha256=manifest_sha,training_follow_up=training_follow_up)
    artifact=EvaluationArtifact(schema_version="1.0.0",evaluation_id=f"{spec_id}:{horizon}",spec_id=spec_id,
        preregistration_sha256=preregistration_sha256(preregistration),cohort_id=f"{spec_id}:{fold_id}",cohort_size=len(ids),
        baseline_model_id=baseline_model_id,challenger_model_id=challenger_model_id,
        population_fingerprint=hashlib.sha256("\n".join(ids).encode()).hexdigest(),baseline_row_ids=ids,challenger_row_ids=ids,
        fold_id=fold_id,horizon=horizon,readiness_manifest_sha256=manifest_sha,evaluation_input_sha256=hashlib.sha256(replay_bytes).hexdigest(),fit_cutoff=window.model_fit_cutoff,
        evaluated_at=evaluated_at,final_holdout_accessed=True,metrics=tuple(metric_results),decision=decision,
        reason="derived from frozen paired evaluation",cluster_unit=spec.cluster_unit,calibration_ok=calibration_ok,
        subgroup_results=subgroup_results,interval_diagnostics=tuple(interval_diagnostics),calibration_evidence=calibration_evidence)
    artifact.validate_against(preregistration,readiness)
    return artifact
