from __future__ import annotations

from copy import deepcopy
from datetime import date
import json
from pathlib import Path

import pytest

from baseball_core.identity import Affiliation, AffiliationRegistry, stable_internal_id
from milb_engine.statsapi_milb import (
    IncompleteMilbPayload, aggregate_player_seasons, canonical_level,
    classification_era, discover_teams, normalize_game, schedule_games,
)

DAY = date(2025, 7, 10)

def _teams(sport=13):
    return {"totalItems": 2, "teams": [
        {"id": 10, "name": "Pine Foxes", "sport": {"id": sport, "name": "High-A"},
         "league": {"id": 100, "name": "South Atlantic League"}, "parentOrg": {"id": 1}, "venue": {"id": 1000}},
        {"id": 20, "name": "Lake Owls", "sport": {"id": sport, "name": "High-A"},
         "league": {"id": 100, "name": "South Atlantic League"}, "parentOrg": {"id": 2}, "venue": {"id": 2000}},
    ]}

def _line(pa, ab, hits):
    return {"plateAppearances": pa, "atBats": ab, "runs": 0, "hits": hits, "doubles": 0,
            "triples": 0, "homeRuns": 0, "rbi": 0, "baseOnBalls": pa-ab,
            "strikeOuts": 0, "stolenBases": 0, "caughtStealing": 0,
            "sacFlies": 0, "sacBunts": 0, "totalBases": hits}

def _game():
    schedule = {"gamePk": 77, "season": "2025", "officialDate": DAY.isoformat(),
        "gameType": "R", "sport": {"id": 13},
        "status": {"abstractGameState": "Final", "detailedState": "Final"},
        "teams": {"away": {"team": {"id": 10}}, "home": {"team": {"id": 20}}}}
    away, home = _line(2, 1, 1), _line(1, 1, 0)
    box = {"teams": {
        "away": {"teamStats": {"batting": away, "pitching": {"inningsPitched": "0.1", "battersFaced": 1,
            "hits": 0, "runs": 0, "earnedRuns": 0, "baseOnBalls": 0, "strikeOuts": 1, "homeRuns": 0}}, "players": {
            "ID101": {"person": {"id": 101, "fullName": "Prospect"}, "stats": {"batting": away}},
            "ID201": {"person": {"id": 201, "fullName": "Pitcher"}, "stats": {"pitching": {
                "inningsPitched": "0.1", "battersFaced": 1, "hits": 0, "runs": 0,
                "earnedRuns": 0, "baseOnBalls": 0, "strikeOuts": 1, "homeRuns": 0}}}}},
        "home": {"teamStats": {"batting": home, "pitching": {"inningsPitched": "0.0", "battersFaced": 2,
            "hits": 1, "runs": 0, "earnedRuns": 0, "baseOnBalls": 1, "strikeOuts": 0, "homeRuns": 0}}, "players": {
            "ID102": {"person": {"id": 102, "fullName": "Other"}, "stats": {"batting": home}},
            "ID202": {"person": {"id": 202, "fullName": "Home Pitcher"}, "stats": {"pitching": {
                "inningsPitched": "0.0", "battersFaced": 2, "hits": 1, "runs": 0,
                "earnedRuns": 0, "baseOnBalls": 1, "strikeOuts": 0, "homeRuns": 0}}}}}}}
    return schedule, box

def test_classification_and_affiliation_are_effective_dated():
    assert canonical_level(sport_id=13, season=2019, classification="Class A Advanced") == "High-A"
    assert classification_era(2019) == "pre_2021_structure"
    assert classification_era(2021) == "post_2021_reorganization"
    assert canonical_level(sport_id=16, season=2025, league_name="Dominican Summer League") == "DSL"
    assert canonical_level(sport_id=16, season=2025, league_name="Arizona Complex League") == "Complex"
    team_id = stable_internal_id("team", "mlb_statsapi", 10)
    registry = AffiliationRegistry([Affiliation(team_id=team_id, organization_id="historical-org",
        level_id="High-A", league_id="league", valid_from=date(2025, 1, 1), valid_through=date(2025, 12, 31),
        source_id="mlb_statsapi", source_revision="fixture")])
    teams, conflicts = discover_teams(_teams(), season=2025, sport_id=13, affiliation_registry=registry)
    pine = next(row for row in teams if row["source_team_id"] == "10")
    assert pine["organization_id"] == "historical-org" and pine["affiliation_basis"] == "effective_registry"
    assert conflicts[0]["reason"] == "affiliation_source_conflict"

def test_schedule_totals_and_sport_are_validated():
    game, _ = _game()
    payload = {"totalGames": 1, "dates": [{"date": DAY.isoformat(), "totalGames": 1, "games": [game]}]}
    assert schedule_games(payload, expected_start=DAY, expected_end=DAY, sport_id=13) == (game,)
    with pytest.raises(IncompleteMilbPayload, match="declared 2"):
        schedule_games({**payload, "totalGames": 2}, expected_start=DAY, expected_end=DAY, sport_id=13)
    wrong = deepcopy(payload); wrong["dates"][0]["games"][0]["sport"]["id"] = 14
    with pytest.raises(IncompleteMilbPayload, match="different sport"):
        schedule_games(wrong, expected_start=DAY, expected_end=DAY, sport_id=13)

def test_game_counts_use_discovered_identity_and_partial_is_not_complete():
    teams, _ = discover_teams(_teams(), season=2025, sport_id=13)
    team_index = {row["source_team_id"]: row for row in teams}
    schedule, box = _game()
    rows = normalize_game(schedule, box, team_index=team_index, artifact={"metadata_path": "raw/box.json"})
    assert rows["game"][0]["is_complete"] is True
    assert len(rows["team_game"]) == 2
    assert {row["person_id"] for row in rows["population"]} == {
        stable_internal_id("person", "mlb_statsapi", value) for value in (101, 102, 201, 202)}
    assert rows["player_game_pitching"][0]["outs"] == 1
    aggregate = aggregate_player_seasons(rows["player_game_batting"], kind="batting")
    assert sum(row["plate_appearances"] for row in aggregate) == 3
    partial = deepcopy(schedule); partial["status"] = {"abstractGameState": "Live", "detailedState": "In Progress"}
    partial_rows = normalize_game(partial, box, team_index=team_index, artifact={})
    assert partial_rows["game"][0]["is_partial"] is True
    assert all(row["outcome_complete"] is False for row in partial_rows["player_game_batting"])

def test_boxscore_presence_enumerates_statless_players_and_missing_final_counts_fail():
    teams, _ = discover_teams(_teams(), season=2025, sport_id=13)
    team_index = {row["source_team_id"]: row for row in teams}
    schedule, box = _game()
    box["teams"]["away"]["players"]["ID999"] = {
        "person": {"id": 999, "fullName": "Pinch Runner"}, "stats": {}
    }
    rows = normalize_game(schedule, box, team_index=team_index, artifact={})
    assert stable_internal_id("person", "mlb_statsapi", 999) in {
        row["person_id"] for row in rows["population"]
    }
    assert not any(row["person_id"] == stable_internal_id("person", "mlb_statsapi", 999)
                   for row in rows["player_game_batting"])
    del box["teams"]["away"]["teamStats"]["batting"]["hits"]
    with pytest.raises(IncompleteMilbPayload, match="mandatory away team"):
        normalize_game(schedule, box, team_index=team_index, artifact={})

def test_abstract_final_does_not_override_detailed_suspension_and_final_reconciles():
    teams, _ = discover_teams(_teams(), season=2025, sport_id=13, known_organization_ids={1, 2})
    team_index = {row["source_team_id"]: row for row in teams}
    schedule, box = _game()
    schedule["status"] = {"abstractGameState": "Final", "detailedState": "Suspended"}
    partial = normalize_game(schedule, box, team_index=team_index, artifact={})
    assert partial["game"][0]["completion_status"] == "partial"
    assert all(row["outcome_complete"] is False for row in partial["team_game"])

    final_schedule, final_box = _game()
    original = final_box["teams"]["away"]["players"]["ID101"]["stats"]["batting"]
    final_box["teams"]["away"]["players"]["ID101"]["stats"]["batting"] = {**original, "hits": 0}
    with pytest.raises(IncompleteMilbPayload, match="unreconciled away batting hits"):
        normalize_game(final_schedule, final_box, team_index=team_index, artifact={})
    final_box["teams"]["away"]["players"] = {}
    with pytest.raises(IncompleteMilbPayload, match="player boxscore mapping"):
        normalize_game(final_schedule, final_box, team_index=team_index, artifact={})
    _, no_pitching = _game()
    del no_pitching["teams"]["home"]["teamStats"]["pitching"]
    with pytest.raises(IncompleteMilbPayload, match="mandatory home team pitching workload"):
        normalize_game(final_schedule, no_pitching, team_index=team_index, artifact={})

def test_game_affiliation_uses_observation_date_across_midseason_swap():
    team_id = stable_internal_id("team", "mlb_statsapi", 10)
    registry = AffiliationRegistry([
        Affiliation(team_id=team_id, organization_id="org-before", level_id="High-A", league_id="league",
            valid_from=date(2025, 1, 1), valid_through=date(2025, 7, 15), source_id="mlb_statsapi", source_revision="a"),
        Affiliation(team_id=team_id, organization_id="org-after", level_id="AA", league_id="league",
            valid_from=date(2025, 7, 16), valid_through=date(2025, 12, 31), source_id="mlb_statsapi", source_revision="b"),
    ])
    teams, _ = discover_teams(_teams(), season=2025, sport_id=13, affiliation_registry=registry,
                              observed_on=date(2025, 7, 1), known_organization_ids={1, 2})
    schedule, box = _game(); schedule["officialDate"] = "2025-08-01"
    rows = normalize_game(schedule, box, team_index={row["source_team_id"]: row for row in teams},
                          artifact={}, affiliation_registry=registry)
    away = next(row for row in rows["team_game"] if row["side"] == "away")
    assert (away["organization_id"], away["level_id"]) == ("org-after", "AA")

def test_source_shaped_fixture_replays_through_production_normalizer():
    fixture = json.loads(Path("tests/fixtures/milb/source_shaped_game.json").read_text())
    teams, _ = discover_teams(_teams(), season=2025, sport_id=13, known_organization_ids={1, 2})
    rows = normalize_game(fixture["schedule"], fixture["boxscore"],
        team_index={row["source_team_id"]: row for row in teams}, artifact={"metadata_path": "raw/source.json"})
    batting = aggregate_player_seasons(rows["player_game_batting"], kind="batting")
    assert sum(row["plate_appearances"] for row in batting) == 7
    assert all(row["observed_games_complete"] for row in batting)

def test_unverified_parent_is_preserved_without_becoming_an_mlb_organization():
    payload = {"totalItems": 1, "teams": [{"id": 999, "name": "Mexican League Club",
        "sport": {"id": 11, "name": "Triple-A"}, "league": {"id": 125, "name": "Mexican League"},
        "parentOrgId": 11}]}
    teams, quarantine = discover_teams(payload, season=2020, sport_id=11,
        known_organization_ids={1, 2}, artifact={"metadata_path": "raw/teams.json"})
    assert teams[0]["organization_id"] is None
    assert teams[0]["affiliation_basis"] == "unresolved_source_context"
    assert quarantine == [{"reason": "unverified_source_parent_organization", "season": 2020,
        "sport_id": 11, "source_team_id": "999", "team_id": teams[0]["team_id"],
        "organization_id": None, "level_id": "AAA", "source_parent_org_id": 11,
        "raw_artifact": "raw/teams.json"}]
