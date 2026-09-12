from datetime import datetime, timezone
import pytest
from baseball_forecast.datasets import load_dataset_contract
from baseball_forecast.labels import PopulationMember, build_calendar_labels
from baseball_forecast.pipeline import build_training_datasets
from baseball_forecast.scores import fit_training_censoring
UTC=timezone.utc

def test_incomplete_followup_is_censored_not_a_nonarrival():
    start=datetime(2025,1,1,tzinfo=UTC); end=datetime(2025,12,31,tzinfo=UTC)
    person=PopulationMember(person_id="p",eligible_at_issue=True,prior_history_observed=True,follow_up_complete=False,follow_up_complete_through=datetime(2025,6,1,tzinfo=UTC))
    row=build_calendar_labels([person],[],target_start=start,target_end=end,target_stat_kind="batting")[0]
    assert row.censored and row.arrived is None and row.workload is None


def test_full_year_nonarrival_uses_exclusive_endpoint_and_left_limit(tmp_path):
    from tests.features.test_asof import ROOT, _annual_examples, _verified_wide_snapshot
    snapshot,_=_verified_wide_snapshot(tmp_path)
    spec_id="survival-returning-12-months-v1"
    result=build_training_datasets(root=tmp_path,
        preregistration_path=ROOT/"config/evaluation/forecast_preregistration.v1.json",
        spec_id=spec_id,fold_id=f"{spec_id}-development",snapshots=(snapshot,),
        examples=_annual_examples(),prohibited_columns=())
    loaded=load_dataset_contract(tmp_path,result.contract_manifest["manifest_path"],
        preregistration_path=ROOT/"config/evaluation/forecast_preregistration.v1.json")
    follow_up=loaded["training_follow_up"]
    censoring=fit_training_censoring(follow_up,fold_id=f"{spec_id}-development",
        horizon=365,time_unit="days",fit_cutoff=loaded["preprocessor"].fit_cutoff)
    assert follow_up[0].duration("days")==365
    assert loaded["labels"][0].censor_time_days==365
    assert censoring.probability_before(365)==1


def test_exclusive_followup_endpoint_must_be_observed_before_fit(tmp_path):
    from tests.features.test_asof import ROOT, _annual_examples, _verified_wide_snapshot, dt, end
    from baseball_forecast.pipeline import CohortExample
    snapshot,_=_verified_wide_snapshot(tmp_path)
    spec_id="survival-returning-12-months-v1"
    examples=(CohortExample(row_id="train",person_id="p",organization_id="10",partition="train",
        feature_cutoff=end(2018,12,31),target_start=dt(2019,1,1),target_end=end(2019,12,31),
        target_stat_kind="batting",veteran_mlb_debut=True),_annual_examples()[1])
    with pytest.raises(ValueError,match="exclusive training follow-up endpoint"):
        build_training_datasets(root=tmp_path,
            preregistration_path=ROOT/"config/evaluation/forecast_preregistration.v1.json",
            spec_id=spec_id,fold_id=f"{spec_id}-development",snapshots=(snapshot,),
            examples=examples,prohibited_columns=())
