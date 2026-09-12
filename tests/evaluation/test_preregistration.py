from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from baseball_forecast.evaluation import (
    CohortReadinessManifest, EvaluationArtifact, EvaluationDecision, Preregistration, ReadinessEvidence,
    canonical_json, load_preregistration, load_release_evaluation, preregistration_sha256,
)
from baseball_forecast.runner import (ObservedOutcome, PairedPrediction, build_paired_evaluation,
                                      evaluation_input_bytes)
from baseball_forecast.scores import TrainingFollowUp
from baseball_forecast.splits import EvaluationRow
from baseball_core.contracts import AvailabilityProvenance
import hashlib
from datetime import timedelta


def eligibility(prereg, spec, n):
    fold=next(f for f in spec.folds if f.final_holdout); window=spec.target_windows[0]
    train=[]; evaluate=[]
    for i in range(n):
        person=f"p{i}"; train_person=f"t{i}" if spec.regime.value=="player_disjoint" else person
        train_org="train"; eval_org="eval" if spec.regime.value=="organization_holdout" else train_org
        provenance=AvailabilityProvenance.EXACT_SOURCE_TIME if spec.vintage.value=="strict_as_issued" else AvailabilityProvenance.RETROSPECTIVE
        end_year=fold.train_end.year-(1 if spec.target_family.value=="survival" else 0)
        offset=end_year-window.target_end.year
        ts=(fold.train_end-timedelta(hours=12) if spec.target_family.value=="game"
            else window.target_start.replace(year=window.target_start.year+offset))
        train_end=(fold.train_end if spec.target_family.value=="game" else window.target_end.replace(year=end_year))
        game_scheduled=ts if spec.target_family.value=="game" else None
        game_confirmed=(game_scheduled-timedelta(hours=1) if game_scheduled is not None
                        and "confirmed-lineup" in window.cutoff_semantics else None)
        train_cutoff=(game_confirmed if game_confirmed is not None else game_scheduled-timedelta(hours=24)
                      if game_scheduled is not None else ts-timedelta(days=1))
        train.append(EvaluationRow(row_id=f"t{i}",person_id=train_person,organization_id=train_org,game_id=f"tg{i}",
            feature_cutoff=train_cutoff,target_start=ts,target_end=train_end,
            follow_up_complete_through=train_end,available_at=train_cutoff-timedelta(seconds=1),availability_provenance=provenance,
            scheduled_first_pitch=game_scheduled,confirmed_lineup_published_at=game_confirmed))
        eval_scheduled=window.target_start+timedelta(hours=48) if spec.target_family.value=="game" else None
        eval_confirmed=(eval_scheduled-timedelta(hours=1) if eval_scheduled is not None
                        and "confirmed-lineup" in window.cutoff_semantics else None)
        eval_cutoff=(eval_confirmed if eval_confirmed is not None else eval_scheduled-timedelta(hours=24)
                     if eval_scheduled is not None else window.issue_cutoff)
        evaluate.append(EvaluationRow(row_id=f"r{i}",person_id=person,organization_id=eval_org,game_id=f"g{i}",
            feature_cutoff=eval_cutoff,target_start=eval_scheduled if eval_scheduled is not None else window.target_start,
            target_end=eval_scheduled+timedelta(hours=3) if eval_scheduled is not None else window.target_end,
            follow_up_complete_through=window.mature_at,available_at=eval_cutoff-timedelta(seconds=1),availability_provenance=provenance,
            scheduled_first_pitch=eval_scheduled,confirmed_lineup_published_at=eval_confirmed))
    th=hashlib.sha256(canonical_json([r.model_dump(mode="json") for r in train])).hexdigest()
    eh=hashlib.sha256(canonical_json([r.model_dump(mode="json") for r in evaluate])).hexdigest()
    cohort=CohortReadinessManifest(schema_version="1.0.0",preregistration_sha256=preregistration_sha256(prereg),
        observed_row_counts={spec.spec_id:n},training_rows_sha256={spec.spec_id:th},evaluation_rows_sha256={spec.spec_id:eh},
        source_snapshot_sha256={spec.spec_id:"f"*64})
    return train,evaluate,cohort


def test_frozen_preregistration_covers_families_regimes_and_real_limits():
    prereg = load_preregistration("config/evaluation/forecast_preregistration.v1.json")
    assert {s.target_family.value for s in prereg.specs} == {"count","rate","arrival","survival","game","career"}
    assert {s.regime.value for s in prereg.specs} >= {"returning_player","player_disjoint","organization_holdout"}
    assert all(not s.supported and s.prerequisites for s in prereg.specs)
    assert all(sum(f.final_holdout for f in s.folds) == 1 for s in prereg.specs)
    assert all(len(s.folds) == 2 and len(s.target_windows) == 1 and s.horizon == s.target_windows[0].horizon for s in prereg.specs)
    assert {s.horizon for s in prereg.specs if s.target_family.value == "arrival"} == {"12_months","24_months","36_months"}
    assert {s.horizon for s in prereg.specs if s.target_family.value == "survival"} == {"12_months","24_months","36_months"}
    assert {s.horizon for s in prereg.specs if s.target_family.value == "career"} == {f"year_{i}" for i in range(1,6)}
    assert max(f.validation_end.year for s in prereg.specs for f in s.folds if not f.final_holdout) == 2020
    assert preregistration_sha256(prereg) == preregistration_sha256(load_preregistration("config/evaluation/forecast_preregistration.v1.json"))


def test_artifact_requires_prereg_hash_nonempty_cohort_and_no_holdout_tuning():
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    base = dict(schema_version="1.0.0", evaluation_id="e", spec_id="s",
                preregistration_sha256="a"*64, cohort_id="c", cohort_size=10,
                baseline_model_id="b", challenger_model_id="x",
                baseline_row_ids=tuple(f"r{i}" for i in range(10)), challenger_row_ids=tuple(f"r{i}" for i in range(10)),
                population_fingerprint=hashlib.sha256("\n".join(f"r{i}" for i in range(10)).encode()).hexdigest(),
                fold_id="f", horizon="h", readiness_manifest_sha256="c"*64, evaluation_input_sha256="d"*64,
                fit_cutoff=now, evaluated_at=now, final_holdout_accessed=True,
                metrics=[{"name":"brier","baseline":.2,"challenger":.1,"paired_difference":.1,
                          "confidence_low":.05,"confidence_high":.15}],
                decision=EvaluationDecision.WINNER, reason="cleared frozen margin",
                cluster_unit="player", calibration_ok=True, calibration_evidence={"method":"fixture"},
                subgroup_results={name:{"support":10,"minimum_support":1,"outcome":"pass"} for name in ("age","level","era","handedness","role","workload","tracking_available")})
    assert EvaluationArtifact(**base).preregistration_sha256 == "a"*64
    with pytest.raises(ValidationError):
        EvaluationArtifact(**(base | {"cohort_size": 0}))
    with pytest.raises(ValidationError, match="holdout"):
        EvaluationArtifact(**(base | {"tuning_after_holdout": True}))


def test_release_validation_binds_readiness_population_fold_metrics_and_decision():
    prereg = load_preregistration("config/evaluation/forecast_preregistration.v1.json")
    spec = prereg.specs[0]; ids = tuple(f"row-{i}" for i in range(spec.minimum_support))
    fingerprint = hashlib.sha256("\n".join(ids).encode()).hexdigest()
    results = [{"name":r.name,"baseline":1.0,"challenger":1.0,"paired_difference":0.0,
                "confidence_low":-r.practical_margin,"confidence_high":r.practical_margin} for r in spec.metrics]
    subgroups = {name:{"support":spec.minimum_support,"minimum_support":1,"outcome":"pass",
        "categories":{"all":{"support":spec.minimum_support,"outcome":"pass","baseline_score":1,"challenger_score":1}}} for name in spec.subgroup_fields}
    digest = preregistration_sha256(prereg)
    artifact = EvaluationArtifact(schema_version="1.0.0", evaluation_id="release", spec_id=spec.spec_id,
        preregistration_sha256=digest, cohort_id="cohort", cohort_size=spec.minimum_support,
        baseline_model_id="baseline", challenger_model_id="challenger", population_fingerprint=fingerprint,
        baseline_row_ids=ids, challenger_row_ids=ids, fold_id=next(f.fold_id for f in spec.folds if f.final_holdout), horizon=spec.horizon,
        readiness_manifest_sha256="d"*64, evaluation_input_sha256="e"*64, fit_cutoff=spec.target_windows[0].model_fit_cutoff,
        evaluated_at=datetime(2026,1,2,tzinfo=timezone.utc), final_holdout_accessed=True,
        metrics=results, decision="tie", reason="interval crosses margin", cluster_unit="player",
        calibration_ok=True, calibration_evidence={"method":"fixture"}, subgroup_results=subgroups,
        interval_diagnostics=[{"nominal":band,"baseline_coverage":band/100,"challenger_coverage":band/100,
            "baseline_width":1,"challenger_width":1,"support":spec.minimum_support,"independent_clusters":30,
            "predicted_interval_mass":band/100,"challenger_coverage_interval":[band/100,band/100],
            "challenger_width_interval":[1,1],"predicted_interval_mass_interval":[band/100,band/100]} for band in (50,80,95)])
    readiness = ReadinessEvidence(schema_version="1.0.0", preregistration_sha256=digest,
        manifest_sha256="d"*64, verified=True, ready_spec_ids=(spec.spec_id,),
        observed_row_counts={spec.spec_id:spec.minimum_support})
    artifact.validate_against(prereg, readiness)
    with pytest.raises(ValueError, match="population"):
        artifact.model_copy(update={"population_fingerprint":"e"*64}).validate_against(prereg, readiness)
    with pytest.raises(ValueError, match="decision"):
        artifact.model_copy(update={"decision":EvaluationDecision.WINNER}).validate_against(prereg, readiness)


@pytest.mark.parametrize("lane", ["day-ahead", "confirmed-lineup"])
def test_common_runner_enforces_and_replays_exact_game_issuance(tmp_path, lane):
    prereg=load_preregistration("config/evaluation/forecast_preregistration.v1.json")
    spec=next(s for s in prereg.specs if s.target_family.value=="game" and lane in s.spec_id); n=spec.minimum_support
    groups={name:"all" for name in spec.subgroup_fields}
    outcomes=[ObservedOutcome(row_id=f"r{i}",actual=i%2,subgroups=groups) for i in range(n)]
    predictions=[PairedPrediction(row_id=f"r{i}",baseline_point=.5,challenger_point=.5) for i in range(n)]
    digest=preregistration_sha256(prereg)
    train,evaluate,cohort=eligibility(prereg,spec,n); manifest_sha=hashlib.sha256(canonical_json(cohort)).hexdigest()
    ready=ReadinessEvidence(schema_version="1.0.0",preregistration_sha256=digest,manifest_sha256=manifest_sha,
        verified=True,ready_spec_ids=(spec.spec_id,),observed_row_counts={spec.spec_id:n})
    artifact=build_paired_evaluation(preregistration=prereg,readiness=ready,spec_id=spec.spec_id,
        horizon=spec.horizon,fold_id=next(f.fold_id for f in spec.folds if f.final_holdout),train_rows=train,evaluation_rows=evaluate,outcomes=outcomes,predictions=predictions,
        baseline_model_id="b",challenger_model_id="c",evaluated_at=datetime(2026,1,2,tzinfo=timezone.utc),
        cohort_manifest=cohort)
    assert artifact.decision is EvaluationDecision.INSUFFICIENT_SUPPORT
    fold=next(f for f in spec.folds if f.final_holdout); now=datetime(2026,1,2,tzinfo=timezone.utc)
    replay=evaluation_input_bytes(spec_id=spec.spec_id,horizon=spec.horizon,fold_id=fold.fold_id,
        train_rows=train,evaluation_rows=evaluate,outcomes=outcomes,predictions=predictions,baseline_model_id="b",
        challenger_model_id="c",evaluated_at=now,readiness_manifest_sha256=manifest_sha)
    files=[tmp_path/name for name in ("p.json","r.json","c.json","i.json","a.json")]
    for path,data in zip(files,(canonical_json(prereg),canonical_json(ready),canonical_json(cohort),replay,canonical_json(artifact)),strict=True): path.write_bytes(data)
    assert load_release_evaluation(files[4],preregistration_path=files[0],readiness_path=files[1],
        cohort_manifest_path=files[2],evaluation_input_path=files[3]) == artifact
    for side in ("train", "evaluation"):
        bad_train=list(train); bad_eval=list(evaluate); rows=bad_train if side=="train" else bad_eval
        rows[0]=rows[0].model_copy(update={"feature_cutoff":rows[0].feature_cutoff+timedelta(seconds=1)})
        bad_cohort=cohort.model_copy(update={
            "training_rows_sha256":{spec.spec_id:hashlib.sha256(canonical_json([r.model_dump(mode="json") for r in bad_train])).hexdigest()},
            "evaluation_rows_sha256":{spec.spec_id:hashlib.sha256(canonical_json([r.model_dump(mode="json") for r in bad_eval])).hexdigest()}})
        bad_ready=ready.model_copy(update={"manifest_sha256":hashlib.sha256(canonical_json(bad_cohort)).hexdigest()})
        with pytest.raises(ValueError,match="event-relative issuance"):
            build_paired_evaluation(preregistration=prereg,readiness=bad_ready,spec_id=spec.spec_id,horizon=spec.horizon,
                fold_id=fold.fold_id,train_rows=bad_train,evaluation_rows=bad_eval,outcomes=outcomes,predictions=predictions,
                baseline_model_id="b",challenger_model_id="c",evaluated_at=now,cohort_manifest=bad_cohort)
    missing=list(evaluate); missing[0]=missing[0].model_copy(update={"scheduled_first_pitch":None})
    missing_cohort=cohort.model_copy(update={"evaluation_rows_sha256":{spec.spec_id:
        hashlib.sha256(canonical_json([r.model_dump(mode="json") for r in missing])).hexdigest()}})
    missing_ready=ready.model_copy(update={"manifest_sha256":hashlib.sha256(canonical_json(missing_cohort)).hexdigest()})
    with pytest.raises(ValueError,match="event-relative issuance"):
        build_paired_evaluation(preregistration=prereg,readiness=missing_ready,spec_id=spec.spec_id,horizon=spec.horizon,
            fold_id=fold.fold_id,train_rows=train,evaluation_rows=missing,outcomes=outcomes,predictions=predictions,
            baseline_model_id="b",challenger_model_id="c",evaluated_at=now,cohort_manifest=missing_cohort)


@pytest.mark.parametrize("family", ["count", "rate", "arrival", "survival", "game", "career"])
def test_every_family_builds_and_public_loader_recomputes(tmp_path, family):
    original = load_preregistration("config/evaluation/forecast_preregistration.v1.json")
    selected = next(spec for spec in original.specs if spec.target_family.value == family)
    selected = selected.model_copy(update={
        "minimum_support": 30, "minimum_independent_clusters": 2, "bootstrap_replicates": 100,
        "calibration": selected.calibration.model_copy(update={"minimum_bin_size": 30}),
    })
    prereg = original.model_copy(update={"specs": (selected,)})
    digest = preregistration_sha256(prereg)
    n = 30; groups = {name:"all" for name in selected.subgroup_fields}
    train_rows,evaluation_rows,cohort=eligibility(prereg,selected,n)
    outcomes=[]; predictions=[]
    for i in range(n):
        binary = family in {"arrival","game","survival"}
        actual = float(i % 2) if binary else float(i % 5)
        extra = {"event_time": float(180 if i % 2 else 365), "event_observed": bool(i % 2)} if family == "survival" else {}
        outcomes.append(ObservedOutcome(row_id=f"r{i}",actual=actual,exposure=i+1,subgroups=groups,**extra))
        samples=(actual-1,actual+1)
        predictions.append(PairedPrediction(row_id=f"r{i}",baseline_point=.5 if binary else actual,
            challenger_point=.5 if binary else actual,baseline_samples=samples,challenger_samples=samples))
    fold = next(f for f in selected.folds if f.final_holdout)
    training_follow_up = []
    if family == "survival":
        training_follow_up=[TrainingFollowUp(row_id=f"t{i}",origin=train_rows[i].target_start,
            observed_end=train_rows[i].target_start+timedelta(days=selected.target_windows[0].score_horizon),
            event_observed=True) for i in range(n)]
        cohort=cohort.model_copy(update={"training_follow_up_sha256":{selected.spec_id:
            hashlib.sha256(canonical_json([r.model_dump(mode="json") for r in training_follow_up])).hexdigest()}})
    cohort_bytes=canonical_json(cohort); manifest_sha=hashlib.sha256(cohort_bytes).hexdigest()
    readiness=ReadinessEvidence(schema_version="1.0.0",preregistration_sha256=digest,
        manifest_sha256=manifest_sha,verified=True,ready_spec_ids=(selected.spec_id,),
        observed_row_counts={selected.spec_id:n})
    now=datetime(2026,1,2,tzinfo=timezone.utc)
    artifact=build_paired_evaluation(preregistration=prereg,readiness=readiness,spec_id=selected.spec_id,
        horizon=selected.horizon,fold_id=fold.fold_id,train_rows=train_rows,evaluation_rows=evaluation_rows,outcomes=outcomes,predictions=predictions,
        baseline_model_id="b",challenger_model_id="c",evaluated_at=now,
        cohort_manifest=cohort,training_follow_up=training_follow_up)
    replay=evaluation_input_bytes(spec_id=selected.spec_id,horizon=selected.horizon,fold_id=fold.fold_id,train_rows=train_rows,evaluation_rows=evaluation_rows,
        outcomes=outcomes,predictions=predictions,baseline_model_id="b",challenger_model_id="c",
        evaluated_at=now,readiness_manifest_sha256=manifest_sha,training_follow_up=training_follow_up)
    paths={name:tmp_path/name for name in ("prereg.json","ready.json","cohort.json","input.json","artifact.json")}
    paths["prereg.json"].write_bytes(canonical_json(prereg)); paths["ready.json"].write_bytes(canonical_json(readiness))
    paths["cohort.json"].write_bytes(cohort_bytes); paths["input.json"].write_bytes(replay)
    paths["artifact.json"].write_bytes(canonical_json(artifact))
    loaded=load_release_evaluation(paths["artifact.json"],preregistration_path=paths["prereg.json"],
        readiness_path=paths["ready.json"],cohort_manifest_path=paths["cohort.json"],evaluation_input_path=paths["input.json"])
    assert loaded == artifact
    with pytest.raises(ValueError,match="predates the frozen label maturity"):
        artifact.model_copy(update={"evaluated_at":datetime(2020,1,1,tzinfo=timezone.utc)}).validate_against(prereg,readiness)
    if family == "count":
        with pytest.raises(ValueError,match="before the frozen label maturity"):
            build_paired_evaluation(preregistration=prereg,readiness=readiness,spec_id=selected.spec_id,
                horizon=selected.horizon,fold_id=fold.fold_id,train_rows=train_rows,evaluation_rows=evaluation_rows,
                outcomes=outcomes,predictions=predictions,baseline_model_id="b",challenger_model_id="c",
                evaluated_at=datetime(2020,1,1,tzinfo=timezone.utc),cohort_manifest=cohort)
        shifted=list(evaluation_rows)
        shifted[0]=shifted[0].model_copy(update={"feature_cutoff":datetime(2025,6,30,tzinfo=timezone.utc),
            "target_start":datetime(2025,7,1,tzinfo=timezone.utc)})
        shifted_cohort=cohort.model_copy(update={"evaluation_rows_sha256":{selected.spec_id:
            hashlib.sha256(canonical_json([r.model_dump(mode="json") for r in shifted])).hexdigest()}})
        shifted_manifest=hashlib.sha256(canonical_json(shifted_cohort)).hexdigest()
        shifted_ready=readiness.model_copy(update={"manifest_sha256":shifted_manifest})
        shifted_replay=evaluation_input_bytes(spec_id=selected.spec_id,horizon=selected.horizon,fold_id=fold.fold_id,
            train_rows=train_rows,evaluation_rows=shifted,outcomes=outcomes,predictions=predictions,
            baseline_model_id="b",challenger_model_id="c",evaluated_at=now,
            readiness_manifest_sha256=shifted_manifest,training_follow_up=training_follow_up)
        shifted_artifact=artifact.model_copy(update={"readiness_manifest_sha256":shifted_manifest,
            "evaluation_input_sha256":hashlib.sha256(shifted_replay).hexdigest()})
        paths["ready.json"].write_bytes(canonical_json(shifted_ready)); paths["cohort.json"].write_bytes(canonical_json(shifted_cohort))
        paths["input.json"].write_bytes(shifted_replay); paths["artifact.json"].write_bytes(canonical_json(shifted_artifact))
        with pytest.raises(ValueError,match="frozen target window"):
            load_release_evaluation(paths["artifact.json"],preregistration_path=paths["prereg.json"],
                readiness_path=paths["ready.json"],cohort_manifest_path=paths["cohort.json"],evaluation_input_path=paths["input.json"])
        paths["ready.json"].write_bytes(canonical_json(readiness)); paths["cohort.json"].write_bytes(cohort_bytes)
        paths["input.json"].write_bytes(replay); paths["artifact.json"].write_bytes(canonical_json(artifact))
    if family == "survival":
        bad=list(training_follow_up); bad[0]=bad[0].model_copy(update={"observed_end":fold.fit_cutoff+timedelta(days=1)})
        bad_cohort=cohort.model_copy(update={"training_follow_up_sha256":{selected.spec_id:
            hashlib.sha256(canonical_json([r.model_dump(mode="json") for r in bad])).hexdigest()}})
        bad_sha=hashlib.sha256(canonical_json(bad_cohort)).hexdigest()
        bad_ready=readiness.model_copy(update={"manifest_sha256":bad_sha})
        with pytest.raises(ValueError,match="interval"):
            build_paired_evaluation(preregistration=prereg,readiness=bad_ready,spec_id=selected.spec_id,
                horizon=selected.horizon,fold_id=fold.fold_id,train_rows=train_rows,evaluation_rows=evaluation_rows,
                outcomes=outcomes,predictions=predictions,baseline_model_id="b",challenger_model_id="c",
                evaluated_at=now,cohort_manifest=bad_cohort,training_follow_up=bad)
    tampered=artifact.model_copy(update={"reason":"tampered summary"})
    paths["artifact.json"].write_bytes(canonical_json(tampered))
    with pytest.raises(ValueError,match="reproduce"):
        load_release_evaluation(paths["artifact.json"],preregistration_path=paths["prereg.json"],
            readiness_path=paths["ready.json"],cohort_manifest_path=paths["cohort.json"],evaluation_input_path=paths["input.json"])


def test_large_one_cluster_cohort_and_exact_horizon_mismatch_reject():
    prereg=load_preregistration("config/evaluation/forecast_preregistration.v1.json")
    spec=next(s for s in prereg.specs if s.target_family.value=="arrival" and s.horizon=="12_months")
    n=spec.minimum_support; digest=preregistration_sha256(prereg); groups={name:"all" for name in spec.subgroup_fields}
    outcomes=[ObservedOutcome(row_id=f"r{i}",actual=i%2,subgroups=groups) for i in range(n)]
    predictions=[PairedPrediction(row_id=f"r{i}",baseline_point=.5,challenger_point=.5) for i in range(n)]
    train,evaluate,cohort=eligibility(prereg,spec,n)
    evaluate=[row.model_copy(update={"person_id":"only"}) for row in evaluate]
    cohort=cohort.model_copy(update={"evaluation_rows_sha256":{spec.spec_id:hashlib.sha256(canonical_json([r.model_dump(mode="json") for r in evaluate])).hexdigest()}})
    manifest_sha=hashlib.sha256(canonical_json(cohort)).hexdigest()
    ready=ReadinessEvidence(schema_version="1.0.0",preregistration_sha256=digest,manifest_sha256=manifest_sha,
        verified=True,ready_spec_ids=(spec.spec_id,),observed_row_counts={spec.spec_id:n})
    kwargs=dict(preregistration=prereg,readiness=ready,spec_id=spec.spec_id,
        fold_id=next(f.fold_id for f in spec.folds if f.final_holdout),train_rows=train,evaluation_rows=evaluate,outcomes=outcomes,predictions=predictions,
        baseline_model_id="b",challenger_model_id="c",evaluated_at=datetime(2026,1,2,tzinfo=timezone.utc),
        cohort_manifest=cohort)
    with pytest.raises(ValueError,match="independent clusters"):
        build_paired_evaluation(horizon=spec.horizon,**kwargs)
    with pytest.raises(ValueError,match="exactly match"):
        build_paired_evaluation(horizon="24_months",**kwargs)


def test_public_survival_endpoint_scores_and_replays_with_zero_curve_tail(tmp_path):
    original=load_preregistration("config/evaluation/forecast_preregistration.v1.json")
    selected=next(s for s in original.specs if s.target_family.value=="survival" and s.horizon=="12_months")
    selected=selected.model_copy(update={"bootstrap_replicates":100})
    prereg=original.model_copy(update={"specs":(selected,)})
    n=500; train,evaluate,cohort=eligibility(prereg,selected,n); groups={name:"all" for name in selected.subgroup_fields}
    outcomes=[ObservedOutcome(row_id=f"r{i}",actual=0,subgroups=groups,event_time=365,event_observed=False) for i in range(n)]
    predictions=[PairedPrediction(row_id=f"r{i}",baseline_point=0,challenger_point=.9) for i in range(n)]
    follow=[TrainingFollowUp(row_id=f"t{i}",origin=train[i].target_start,
        observed_end=train[i].target_start+timedelta(days=400),event_observed=False) for i in range(n)]
    cohort=cohort.model_copy(update={"training_follow_up_sha256":{selected.spec_id:
        hashlib.sha256(canonical_json([r.model_dump(mode="json") for r in follow])).hexdigest()}})
    digest=preregistration_sha256(prereg); cohort_bytes=canonical_json(cohort); manifest=hashlib.sha256(cohort_bytes).hexdigest()
    ready=ReadinessEvidence(schema_version="1.0.0",preregistration_sha256=digest,manifest_sha256=manifest,
        verified=True,ready_spec_ids=(selected.spec_id,),observed_row_counts={selected.spec_id:n})
    fold=next(f for f in selected.folds if f.final_holdout); now=datetime(2026,1,2,tzinfo=timezone.utc)
    artifact=build_paired_evaluation(preregistration=prereg,readiness=ready,spec_id=selected.spec_id,
        horizon=selected.horizon,fold_id=fold.fold_id,train_rows=train,evaluation_rows=evaluate,outcomes=outcomes,
        predictions=predictions,baseline_model_id="b",challenger_model_id="c",evaluated_at=now,
        cohort_manifest=cohort,training_follow_up=follow)
    metric=next(m for m in artifact.metrics if m.name=="ipcw_brier")
    assert metric.baseline == pytest.approx(1) and metric.challenger == pytest.approx(.01)
    replay=evaluation_input_bytes(spec_id=selected.spec_id,horizon=selected.horizon,fold_id=fold.fold_id,
        train_rows=train,evaluation_rows=evaluate,outcomes=outcomes,predictions=predictions,baseline_model_id="b",
        challenger_model_id="c",evaluated_at=now,readiness_manifest_sha256=manifest,training_follow_up=follow)
    paths={name:tmp_path/name for name in ("p.json","r.json","c.json","i.json","a.json")}
    for path,data in zip(paths.values(),(canonical_json(prereg),canonical_json(ready),cohort_bytes,replay,canonical_json(artifact)),strict=True): path.write_bytes(data)
    assert load_release_evaluation(paths["a.json"],preregistration_path=paths["p.json"],readiness_path=paths["r.json"],
        cohort_manifest_path=paths["c.json"],evaluation_input_path=paths["i.json"]) == artifact


def test_supported_category_regression_cannot_cancel_in_pooled_score():
    original=load_preregistration("config/evaluation/forecast_preregistration.v1.json")
    spec=next(s for s in original.specs if s.target_family.value=="count")
    spec=spec.model_copy(update={"minimum_support":40,"minimum_independent_clusters":2,"bootstrap_replicates":100,
        "calibration":spec.calibration.model_copy(update={"minimum_bin_size":20})})
    prereg=original.model_copy(update={"specs":(spec,)}); digest=preregistration_sha256(prereg)
    outcomes=[]; predictions=[]
    for i in range(40):
        groups={name:("young" if name=="age" and i<20 else "old" if name=="age" else "all") for name in spec.subgroup_fields}
        outcomes.append(ObservedOutcome(row_id=f"r{i}",actual=0,subgroups=groups))
        baseline=0 if i<20 else 2; challenger=2 if i<20 else 0
        predictions.append(PairedPrediction(row_id=f"r{i}",baseline_point=baseline,challenger_point=challenger,
            baseline_samples=(baseline,baseline),challenger_samples=(challenger,challenger)))
    train,evaluate,cohort=eligibility(prereg,spec,40); manifest_sha=hashlib.sha256(canonical_json(cohort)).hexdigest()
    ready=ReadinessEvidence(schema_version="1.0.0",preregistration_sha256=digest,manifest_sha256=manifest_sha,
        verified=True,ready_spec_ids=(spec.spec_id,),observed_row_counts={spec.spec_id:40})
    artifact=build_paired_evaluation(preregistration=prereg,readiness=ready,spec_id=spec.spec_id,horizon=spec.horizon,
        fold_id=next(f.fold_id for f in spec.folds if f.final_holdout),train_rows=train,evaluation_rows=evaluate,outcomes=outcomes,predictions=predictions,
        baseline_model_id="b",challenger_model_id="c",evaluated_at=datetime(2026,1,2,tzinfo=timezone.utc),
        cohort_manifest=cohort)
    assert artifact.subgroup_results["age"].outcome == "regression"
    assert artifact.decision is EvaluationDecision.LOSS


def test_public_builder_rejects_disjoint_leakage_and_missing_subgroup():
    original=load_preregistration("config/evaluation/forecast_preregistration.v1.json")
    spec=next(s for s in original.specs if s.target_family.value=="rate")
    spec=spec.model_copy(update={"minimum_support":30,"minimum_independent_clusters":2,"bootstrap_replicates":100,
        "calibration":spec.calibration.model_copy(update={"minimum_bin_size":30})})
    prereg=original.model_copy(update={"specs":(spec,)}); n=30
    train,evaluate,cohort=eligibility(prereg,spec,n)
    groups={name:"all" for name in spec.subgroup_fields}; outcomes=[]; predictions=[]
    for i in range(n):
        outcomes.append(ObservedOutcome(row_id=f"r{i}",actual=0,subgroups=groups))
        predictions.append(PairedPrediction(row_id=f"r{i}",baseline_point=0,challenger_point=0,
            baseline_samples=(0,),challenger_samples=(0,)))
    leaking=list(evaluate); leaking[0]=leaking[0].model_copy(update={"person_id":train[0].person_id})
    cohort=cohort.model_copy(update={"evaluation_rows_sha256":{spec.spec_id:
        hashlib.sha256(canonical_json([r.model_dump(mode="json") for r in leaking])).hexdigest()}})
    manifest_sha=hashlib.sha256(canonical_json(cohort)).hexdigest(); digest=preregistration_sha256(prereg)
    ready=ReadinessEvidence(schema_version="1.0.0",preregistration_sha256=digest,manifest_sha256=manifest_sha,
        verified=True,ready_spec_ids=(spec.spec_id,),observed_row_counts={spec.spec_id:n})
    kwargs=dict(preregistration=prereg,readiness=ready,spec_id=spec.spec_id,horizon=spec.horizon,
        fold_id=next(f.fold_id for f in spec.folds if f.final_holdout),train_rows=train,evaluation_rows=leaking,
        outcomes=outcomes,predictions=predictions,baseline_model_id="b",challenger_model_id="c",
        evaluated_at=datetime(2026,1,2,tzinfo=timezone.utc),cohort_manifest=cohort)
    with pytest.raises(ValueError,match="player-disjoint"):
        build_paired_evaluation(**kwargs)
    clean_train,clean_eval,clean_cohort=eligibility(prereg,spec,n)
    bad=list(outcomes); bad[0]=bad[0].model_copy(update={"subgroups":{k:v for k,v in groups.items() if k!="age"}})
    clean_sha=hashlib.sha256(canonical_json(clean_cohort)).hexdigest()
    clean_ready=ready.model_copy(update={"manifest_sha256":clean_sha})
    with pytest.raises(ValueError,match="every subgroup"):
        build_paired_evaluation(**(kwargs|{"train_rows":clean_train,"evaluation_rows":clean_eval,
            "cohort_manifest":clean_cohort,"readiness":clean_ready,"outcomes":bad}))
