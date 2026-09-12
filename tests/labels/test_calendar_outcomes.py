from datetime import datetime, timezone
from baseball_forecast.labels import OutcomeObservation, PopulationMember, build_calendar_labels
from baseball_forecast.datasets import materialize_dataset
UTC=timezone.utc
def dt(y,m,d): return datetime(y,m,d,tzinfo=UTC)

def test_complete_no_appearance_is_zero_but_missing_followup_is_unknown():
    pop=[PopulationMember(person_id="zero",eligible_at_issue=True,prior_history_observed=True,follow_up_complete=True,follow_up_complete_through=dt(2025,12,31)),PopulationMember(person_id="unknown",eligible_at_issue=True,prior_history_observed=True,follow_up_complete=None)]
    labels=build_calendar_labels(pop,[],target_start=dt(2025,1,1),target_end=dt(2025,12,31),target_stat_kind="batting")
    assert [(x.outcome_state,x.workload,x.arrived) for x in labels]==[("unknown",None,None),("observed_zero",0,None)]

def test_postseason_outcomes_do_not_enter_regular_season_target():
    pop=[PopulationMember(person_id="p",eligible_at_issue=True,prior_history_observed=True,follow_up_complete=True,follow_up_complete_through=dt(2025,12,31))]
    outcome=OutcomeObservation(person_id="p",event_at=dt(2025,10,1),exposure=4,successes=2,level_id="MLB",game_type="F")
    assert build_calendar_labels(pop,[outcome],target_start=dt(2025,1,1),target_end=dt(2025,12,31),target_stat_kind="batting")[0].workload==0

def test_label_manifest_explicitly_marks_observed_targets(tmp_path):
    pop=[PopulationMember(person_id="p",eligible_at_issue=True,prior_history_observed=True,follow_up_complete=True,follow_up_complete_through=dt(2025,12,31))]
    rows=build_calendar_labels(pop,[],target_start=dt(2025,1,1),target_end=dt(2025,12,31),target_stat_kind="batting")
    manifest=materialize_dataset(tmp_path,kind="labels",dataset_id="l",rows=rows,
        preregistration_sha256="b"*64,source_snapshot_sha256s=["a"*64],cutoff=dt(2025,12,31).isoformat())
    assert manifest["contains_observed_targets"] is True

def test_observed_arrival_survives_partial_workload_followup():
    pop=[PopulationMember(person_id="p",eligible_at_issue=True,prior_history_observed=True,
        follow_up_complete=False,follow_up_complete_through=dt(2025,7,1),
        arrival_observed_through=dt(2025,7,1),veteran_mlb_debut=False)]
    outcome=OutcomeObservation(person_id="p",event_at=dt(2025,4,1),exposure=1,successes=0,level_id="MLB")
    row=build_calendar_labels(pop,[outcome],target_start=dt(2025,1,1),target_end=dt(2025,12,31),target_stat_kind="batting")[0]
    assert row.arrived is True and row.arrival_at==dt(2025,4,1) and row.workload is None
    assert row.censored is False and row.censor_time_days is None


def test_two_way_workload_is_explicit_and_duplicate_lineage_does_not_double_count():
    member=PopulationMember(person_id="p",eligible_at_issue=True,prior_history_observed=True,
        follow_up_complete=True,follow_up_complete_through=dt(2025,12,31),veteran_mlb_debut=True)
    batting=OutcomeObservation(person_id="p",event_at=dt(2025,6,1),exposure=4,successes=1,
        level_id="MLB",stat_kind="batting",observation_id="bat:p:g",source_snapshot_sha256="a"*64)
    duplicate=batting.model_copy(update={"source_snapshot_sha256":"b"*64})
    pitching=OutcomeObservation(person_id="p",event_at=dt(2025,6,1),exposure=20,successes=2,
        level_id="MLB",stat_kind="pitching",observation_id="pit:p:g")
    rows=(batting,duplicate,pitching)
    assert build_calendar_labels([member],rows,target_start=dt(2025,1,1),target_end=dt(2025,12,31),target_stat_kind="batting")[0].workload==4
    assert build_calendar_labels([member],rows,target_start=dt(2025,1,1),target_end=dt(2025,12,31),target_stat_kind="pitching")[0].workload==20


def test_unknown_prior_debut_does_not_turn_later_workload_into_a_known_arrival():
    member=PopulationMember(person_id="p",eligible_at_issue=True,prior_history_observed=True,
        follow_up_complete=True,follow_up_complete_through=dt(2025,12,31),veteran_mlb_debut=None)
    outcome=OutcomeObservation(person_id="p",event_at=dt(2025,6,1),exposure=4,successes=1,
        level_id="MLB",stat_kind="batting")
    row=build_calendar_labels([member],[outcome],target_start=dt(2025,1,1),target_end=dt(2025,12,31),target_stat_kind="batting")[0]
    assert row.workload==4 and row.arrived is None and row.arrival_at is None and row.censored is True
