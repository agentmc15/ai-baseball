import pytest
from mlb_engine.retrosheet import reconcile_independent_counts

CW=[{"provider":"retrosheet","external_team_id":"TEX","canonical_team_id":"team:140","version":"v1","season":2025},{"provider":"retrosheet","external_team_id":"SEA","canonical_team_id":"team:136","version":"v1","season":2025}]

def test_maps_explicit_game_identity_and_reports_without_replacement():
    reports=reconcile_independent_counts(authoritative=[{"source_game_id":"776","official_date":"2025-07-10","home_team_id":"team:140","away_team_id":"team:136","doubleheader":True,"doubleheader_number":2,"plate_appearances":38,"home_runs":4}],independent=[{"source_game_id":"TEX202507102","date":"2025/07/10","hometeam":"TEX","visteam":"SEA","number":"2","plate_appearances":37,"home_runs":4}],team_crosswalk=CW)
    assert reports[0]["status"]=="disagreement" and reports[0]["metric"]=="plate_appearances"
    assert reports[0]["authoritative_source_game_id"]=="776" and reports[0]["independent_source_game_id"]=="TEX202507102"
    assert reports[1]["status"]=="match" and reports[1]["metric"]=="home_runs"

def test_raw_id_equality_does_not_bypass_crosswalk_and_duplicates_quarantine():
    bad={"source_game_id":"123","date":"2025/07/10","hometeam":"UNKNOWN","visteam":"SEA","number":"0"}
    assert reconcile_independent_counts(authoritative=[],independent=[bad],team_crosswalk=CW)[0]["reason"]=="missing_team_crosswalk_or_game_identity"
    canonical={"official_date":"2025-07-10","home_team_id":"team:140","away_team_id":"team:136","doubleheader":False,"doubleheader_number":1}
    mapped={"date":"2025/07/10","hometeam":"TEX","visteam":"SEA","number":"0"}
    reports=reconcile_independent_counts(authoritative=[canonical,canonical],independent=[mapped],team_crosswalk=CW)
    assert {r["reason"] for r in reports}=={"ambiguous_or_duplicate_game_mapping"}

def test_crosswalk_is_versioned_and_season_specific():
    with pytest.raises(ValueError,match="lacks version"):reconcile_independent_counts(authoritative=[],independent=[],team_crosswalk=[{"provider":"retrosheet"}])
    with pytest.raises(ValueError,match="integer season"):reconcile_independent_counts(authoritative=[],independent=[],team_crosswalk=[{"provider":"retrosheet","external_team_id":"TEX","canonical_team_id":"team:140","version":"v1"}])
