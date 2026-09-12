from datetime import datetime, timezone
from baseball_forecast.labels import OutcomeObservation, PopulationMember, build_calendar_labels
UTC=timezone.utc

def test_population_comes_from_prior_history_and_veteran_path_stays_distinct():
    start=datetime(2025,1,1,tzinfo=UTC); end=datetime(2025,12,31,tzinfo=UTC)
    population=[PopulationMember(person_id="prospect",eligible_at_issue=True,prior_history_observed=True,follow_up_complete=True,follow_up_complete_through=end,veteran_mlb_debut=False),PopulationMember(person_id="veteran",eligible_at_issue=True,prior_history_observed=True,follow_up_complete=True,follow_up_complete_through=end,veteran_mlb_debut=True),PopulationMember(person_id="outcome_only",eligible_at_issue=False,prior_history_observed=False,follow_up_complete=True,follow_up_complete_through=end)]
    outcomes=[OutcomeObservation(person_id="outcome_only",event_at=start,exposure=1,successes=1,level_id="MLB")]
    rows=build_calendar_labels(population,outcomes,target_start=start,target_end=end,target_stat_kind="batting")
    assert [(x.person_id,x.population_path) for x in rows]==[("prospect","prospect_first_arrival"),("veteran","veteran_return")]
