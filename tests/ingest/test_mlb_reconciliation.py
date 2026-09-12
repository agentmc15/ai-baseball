from __future__ import annotations

from mlb_engine.statsapi_games import reconcile


def test_reconciliation_reports_mismatch_with_traceable_game_and_team() -> None:
    records = {"team_game": [{"game_id": "game:mlb_statsapi:9", "team_id": "team:mlb_statsapi:1", "hits": 3, "at_bats": 2, "runs": 1, "home_runs": 0, "rbi": 1, "base_on_balls": 0, "strike_outs": 1, "sac_flies": 0, "total_bases": 3}],
               "player_game_batting": [{"game_id": "game:mlb_statsapi:9", "team_id": "team:mlb_statsapi:1", "hits": 2, "at_bats": 2, "runs": 1, "home_runs": 0, "rbi": 1, "base_on_balls": 0, "strike_outs": 1, "sac_flies": 0, "total_bases": 3}]}
    assert reconcile(records) == [{"game_id": "game:mlb_statsapi:9", "team_id": "team:mlb_statsapi:1", "field": "hits", "boxscore_total": 3, "player_sum": 2, "status": "mismatch"}]


def test_unavailable_player_field_does_not_become_a_false_zero_or_mismatch() -> None:
    records = {"team_game": [{"game_id": "g", "team_id": "t", "hits": 1, "at_bats": 1, "runs": None, "home_runs": None, "rbi": None, "base_on_balls": None, "strike_outs": None, "sac_flies": None, "total_bases": None}],
               "player_game_batting": [{"game_id": "g", "team_id": "t", "hits": 1, "at_bats": None}]}
    reports = reconcile(records)
    assert all(report["status"] != "mismatch" for report in reports)
    assert any(report["field"] == "at_bats" and report["status"] == "missing" and
               report["player_sum"] is None for report in reports)


def test_completed_play_counts_check_batting_bf_and_outs_independently() -> None:
    records = {
        "game": [{"game_id": "g", "home_team_id": "home", "away_team_id": "away",
                  "observed_half_inning_outs": [{"inning": 1, "half_inning": "top", "outs": 1}]}],
        "team_game": [{"game_id": "g", "team_id": "away", "at_bats": 2, "hits": 1,
                       "home_runs": 0, "base_on_balls": 0, "strike_outs": 0,
                       "sac_flies": 0, "total_bases": 1}],
        "player_game_batting": [],
        "player_game_pitching": [{"game_id": "g", "team_id": "home", "person_id": "pitcher",
                                   "batters_faced": 2, "outs": 1}],
        "plate_appearance": [{"game_id": "g", "plate_appearance_id": "7", "person_id": "batter",
                              "pitcher_person_id": "pitcher", "half_inning": "top", "inning": 1,
                              "is_complete": True, "outcome_counts": {"plate_appearances": 1,
                                  "at_bats": 1, "hits": 1, "home_runs": 0, "base_on_balls": 0,
                                  "strike_outs": 0, "sac_flies": 0, "total_bases": 1}}],
    }
    fields = {report["field"] for report in reconcile(records)}
    assert fields >= {"play_at_bats", "play_batters_faced"}
    assert "play_pitching_outs" not in fields
