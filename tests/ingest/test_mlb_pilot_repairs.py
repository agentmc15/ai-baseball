from __future__ import annotations

from copy import deepcopy
from datetime import date

import pytest

from mlb_engine.game_ingest import _schedule_cutoff_reason, _schedule_rank, run_mlb_ingest
from mlb_engine.statsapi_games import GameFetch, IncompleteGamePayload, normalize_game
from tests.ingest.test_mlb import _artifact, _payload
from tests.ingest.test_mlb_workflow import DAY, REGISTRY, Network, _client


def _normalized(schedule, live, box):
    return normalize_game(schedule, GameFetch(
        schedule["gamePk"], (), _artifact("live"), _artifact("box"), live, box))


def test_source_shaped_runner_out_and_pickoff_variants_do_not_count_as_pa():
    schedule, live, box = _payload(status="In Progress")
    live["gameData"]["status"]["abstractGameState"] = "Live"
    base = live["liveData"]["plays"]["allPlays"][0]
    plays = []
    for index, event_type in enumerate(
            ("other_out", "pickoff_error_1b", "pickoff_caught_stealing_2b"), 12):
        play = deepcopy(base)
        play["about"]["atBatIndex"] = index
        play["result"]["eventType"] = event_type
        play["matchup"]["batter"]["id"] = 571448
        play["runners"] = [{"movement": {"isOut": True, "outBase": "2B"},
                            "details": {"runner": {"id": 575929}}}]
        plays.append(play)
    live["liveData"]["plays"]["allPlays"] = plays
    assert _normalized(schedule, live, box)["plate_appearance"] == []


def test_final_trailing_advisory_is_ignored_but_unfinished_batting_remains_strict():
    schedule, live, box = _payload()
    advisory = deepcopy(live["liveData"]["plays"]["allPlays"][0])
    advisory["about"]["atBatIndex"] = 57
    advisory["about"]["isComplete"] = False
    advisory["result"]["eventType"] = "game_advisory"
    expected = len(live["liveData"]["plays"]["allPlays"])
    live["liveData"]["plays"]["allPlays"].append(advisory)
    assert len(_normalized(schedule, live, box)["plate_appearance"]) == expected
    advisory["result"]["eventType"] = "single"
    with pytest.raises(IncompleteGamePayload, match="unfinished plate appearance"):
        _normalized(schedule, live, box)


def test_current_final_status_wins_without_erasing_postponement_history():
    schedule, live, box = _payload()
    schedule["status"] = {"detailedState": "Postponed", "reason": "Rain"}
    game = _normalized(schedule, live, box)["game"][0]
    assert game["completion_status"] == "terminal_final"
    assert game["is_postponed"] is False and game["was_postponed"] is True


def test_cutoff_filter_and_effective_schedule_choice_are_deterministic():
    future = {"officialDate": "2025-07-11", "gameDate": "2025-07-10T23:40:00Z",
              "status": {"detailedState": "Postponed", "abstractGameState": "Final"}}
    assert "exceeds outcome cutoff" in _schedule_cutoff_reason(future, date(2025, 7, 10))
    resumed = {"officialDate": "2025-07-10", "resumeDate": "2025-07-11T19:10:00Z"}
    assert "completion by cutoff is unknown" in _schedule_cutoff_reason(resumed, date(2025, 7, 10))
    played = {"officialDate": "2025-07-10", "gameDate": "2025-07-10T21:05:00Z",
              "status": {"detailedState": "Final", "abstractGameState": "Final"}}
    assert _schedule_rank(played) > _schedule_rank(future)


def test_future_official_date_is_quarantined_before_live_or_box_fetch(tmp_path):
    network = Network()
    network.documents[0]["dates"][0]["games"][0]["officialDate"] = "2025-09-20"
    manifest = run_mlb_ingest(root=tmp_path, source_registry=REGISTRY, seasons=[2025],
        cutoff=DAY, team_ids=[140], start_date=DAY, end_date=DAY,
        _client=_client(tmp_path, network))
    assert manifest["normalized_game_count"] == 0
    assert manifest["incomplete_game_count"] == 1
    assert len(network.urls) == 1
    assert "/schedule?" in network.urls[0]
