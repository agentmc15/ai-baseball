from __future__ import annotations

from copy import deepcopy
from datetime import date
import json
from pathlib import Path

import pytest

from baseball_core.identity import stable_internal_id
from mlb_engine.statsapi_games import GameFetch, IncompleteGamePayload, normalize_game, schedule_games, schedule_windows

SOURCE_FIXTURE = Path(__file__).parents[1] / "fixtures" / "baseball" / "source_samples" / "t02_probe_samples.json"
FROZEN_GAMES = Path(__file__).parents[1] / "fixtures" / "baseball" / "synthetic" / "games.json"


def _artifact(kind: str) -> dict[str, str]:
    return {"metadata_path": f"raw/mlb_statsapi/{kind}.json", "source_revision": f"{kind}-rev"}


def _batting(at_bats: int, hits: int, strike_outs: int, total_bases: int) -> dict[str, int]:
    return {"atBats": at_bats, "runs": 0, "hits": hits, "doubles": 0, "triples": 0,
            "homeRuns": 0, "rbi": 0, "baseOnBalls": 0, "strikeOuts": strike_outs,
            "stolenBases": 0, "caughtStealing": 0, "sacFlies": 0, "sacBunts": 0,
            "totalBases": total_bases}


def _play(index: int, event: str, outs: int) -> dict[str, object]:
    return {"about": {"atBatIndex": index, "isComplete": True, "inning": 1,
                       "halfInning": "top", "endTime": f"2025-07-11T23:1{index}:00Z"},
            "matchup": {"batter": {"id": 101}, "pitcher": {"id": 201},
                        "batSide": {"code": "L"}, "pitchHand": {"code": "R"}},
            "result": {"eventType": event}, "count": {"outs": outs}}


def _payload(*, status: str = "Final", reason: str | None = None):
    schedule = {"gamePk": 77, "season": "2025", "officialDate": "2025-07-11",
                "gameDate": "2025-07-11T23:00:00Z", "gameType": "R", "gameNumber": 2,
                "resumeDate": "2025-07-13T17:00:00Z" if reason else None,
                "status": {"detailedState": status, **({"reason": reason} if reason else {})},
                "teams": {"home": {"team": {"id": 10}}, "away": {"team": {"id": 20}}}}
    live = {"gameData": {"game": {"pk": 77, "type": "R"},
                         "datetime": {"dateTime": "2025-07-11T23:00:00Z", "endTime": "2025-07-13T20:12:00Z"},
                         "status": {"detailedState": status, "abstractGameState": "Final"}},
            "liveData": {"plays": {"allPlays": [_play(1, "single", 0),
                                                    _play(2, "strikeout", 1),
                                                    _play(3, "field_out", 2)]}}}
    away_batting, home_batting = _batting(3, 1, 1, 1), _batting(0, 0, 0, 0)
    batter = {"person": {"id": 101}, "stats": {"batting": away_batting}}
    pitcher = {"person": {"id": 201}, "stats": {"batting": home_batting, "pitching": {
        "inningsPitched": "0.2", "battersFaced": 3, "hits": 1, "runs": 0,
        "earnedRuns": 0, "baseOnBalls": 0, "strikeOuts": 1, "homeRuns": 0}}}
    box = {"teams": {"away": {"teamStats": {"batting": away_batting}, "players": {"ID101": batter}},
                     "home": {"teamStats": {"batting": home_batting}, "players": {"ID201": pitcher}}}}
    return schedule, live, box


def _normalize(*, status: str = "Final", reason: str | None = None):
    schedule, live, box = _payload(status=status, reason=reason)
    return normalize_game(schedule, GameFetch(77, (_artifact("schedule"),), _artifact("live"), _artifact("box"), live, box))


def _source_shape_from_frozen(game: dict[str, object], selected: list[dict[str, object]], game_pk: int):
    """Add explicit source-only completion rows; frozen rows remain selected-event evidence."""
    people = {"person-jl-hitter": 101, "person-two-way": 102}
    event_type = lambda row: ("home_run" if row["hr"] else "double" if row["tb"] == 2
                              else "single" if row["h"] else "walk" if row["bb"]
                              else "sac_fly" if row["sf"] else "strikeout" if row["so"] else "field_out")
    plays: list[dict[str, object]] = []
    outs = 0
    for row in selected:
        event = event_type(row)
        outs += int(event in {"strikeout", "field_out", "sac_fly"})
        play = _play(len(plays), event, outs)
        play["matchup"]["batter"]["id"] = people[row["person_id"]]
        plays.append(play)
    while outs < 3:
        outs += 1
        plays.append(_play(len(plays), "field_out", outs))
        plays[-1]["matchup"]["batter"]["id"] = 103
    for _ in range(3):
        play = _play(len(plays), "strikeout", len(plays) - len(selected) - (3 - outs) + 1)
        play["about"]["halfInning"] = "bottom"
        play["matchup"]["batter"]["id"] = 104
        play["matchup"]["pitcher"]["id"] = 202
        play["count"]["outs"] = sum(p["about"]["halfInning"] == "bottom" for p in plays) + 1
        plays.append(play)

    def line(rows: list[dict[str, object]]) -> dict[str, int]:
        return {"plateAppearances": sum(row["pa"] for row in rows), "atBats": sum(row["ab"] for row in rows),
                "runs": 0, "hits": sum(row["h"] for row in rows), "doubles": sum(row["tb"] == 2 for row in rows),
                "triples": sum(row["tb"] == 3 for row in rows), "homeRuns": sum(row["hr"] for row in rows),
                "rbi": sum(row["rbi"] for row in rows), "baseOnBalls": sum(row["bb"] for row in rows),
                "strikeOuts": sum(row["so"] for row in rows), "stolenBases": 0, "caughtStealing": 0,
                "sacFlies": sum(row["sf"] for row in rows), "sacBunts": 0,
                "totalBases": sum(row["tb"] for row in rows)}

    filler_top = [{"pa": 1, "ab": 1, "h": 0, "hr": 0, "bb": 0, "so": 0,
                   "sf": 0, "tb": 0, "rbi": 0}] * (len(plays) - 3 - len(selected))
    away_rows = selected + filler_top
    home_rows = [{"pa": 1, "ab": 1, "h": 0, "hr": 0, "bb": 0, "so": 1,
                  "sf": 0, "tb": 0, "rbi": 0}] * 3
    away_players: dict[str, object] = {}
    for person_name, person_id in people.items():
        person_rows = [row for row in selected if row["person_id"] == person_name]
        if person_rows:
            away_players[str(person_id)] = {"person": {"id": person_id}, "stats": {"batting": line(person_rows)}}
    if filler_top:
        away_players["103"] = {"person": {"id": 103}, "stats": {"batting": line(filler_top)}}
    away_players["202"] = {"person": {"id": 202}, "stats": {"pitching": {
        "inningsPitched": "1.0", "battersFaced": 3, "hits": 0, "runs": 0, "earnedRuns": 0,
        "baseOnBalls": 0, "strikeOuts": 3, "homeRuns": 0}}}
    home_players = {
        "104": {"person": {"id": 104}, "stats": {"batting": line(home_rows)}},
        "201": {"person": {"id": 201}, "stats": {"pitching": {
            "inningsPitched": "1.0", "battersFaced": len(away_rows), "hits": sum(r["h"] for r in away_rows),
            "runs": 0, "earnedRuns": 0, "baseOnBalls": sum(r["bb"] for r in away_rows),
            "strikeOuts": sum(r["so"] for r in away_rows), "homeRuns": sum(r["hr"] for r in away_rows)}}},
    }
    schedule = {"gamePk": game_pk, "season": "2025", "officialDate": game["official_date"],
                "gameDate": game["scheduled_at"], "gameType": "R", "gameNumber": game["doubleheader_number"],
                "status": {"detailedState": "Final"},
                "teams": {"home": {"team": {"id": 10}}, "away": {"team": {"id": 20}}}}
    if game.get("segments"):
        schedule["resumeDate"] = game["segments"][1]["resumed_at"]
        schedule["status"]["reason"] = "Final after suspended game resumed"
    live = {"gameData": {"game": {"pk": game_pk, "type": "R"}, "datetime": {},
                         "status": {"detailedState": "Final", "abstractGameState": "Final"}},
            "liveData": {"plays": {"allPlays": plays}}}
    box = {"teams": {"away": {"teamStats": {"batting": line(away_rows)}, "players": away_players},
                     "home": {"teamStats": {"batting": line(home_rows)}, "players": home_players}}}
    return schedule, live, box


def test_normalizes_stable_id_counts_and_final_resumption_evidence() -> None:
    source = json.loads(SOURCE_FIXTURE.read_text(encoding="utf-8"))
    assert any(row["source_id"] == "mlb_statsapi" for row in source["samples"])
    rows = _normalize(reason="Completed after suspended game resumed")
    game = rows["game"][0]
    assert game["game_type"] == "R" and game["is_suspended"] and game["is_resumed"]
    assert game["is_complete"] is True and game["completion_status"] == "terminal_final"
    assert game["resume_at"] == "2025-07-13T17:00:00Z"
    assert game["completion_at"] == "2025-07-13T20:12:00Z"
    assert game["home_team_id"] == stable_internal_id("team", "mlb_statsapi", 10)
    batter = next(row for row in rows["player_game_batting"] if row["total_bases"] == 1)
    assert batter["person_id"] == stable_internal_id("person", "mlb_statsapi", 101)
    assert batter["total_bases"] == 1
    assert rows["player_game_pitching"][0]["outs"] == 2
    assert len(rows["plate_appearance"]) == 3


def test_duplicate_team_fetch_contract_and_frozen_handcounts_remain_independent() -> None:
    first, second = _normalize(), _normalize()
    assert first == second and first["game"][0]["source_game_id"] == "77"
    frozen = json.loads(FROZEN_GAMES.read_text(encoding="utf-8"))
    plate_appearances = frozen["canonical_batting_events"]
    assert len(plate_appearances) == 8
    assert {field: sum(row[field] for row in plate_appearances)
            for field in ("pa", "ab", "h", "hr", "bb", "so", "sf", "tb")} == {
                "pa": 8, "ab": 5, "h": 3, "hr": 1, "bb": 2, "so": 1, "sf": 1, "tb": 7,
            }
    assert sum(row["outs"] for row in frozen["pitching_lines"]) == 24
    assert len(frozen["team_fetches"]) == 8
    assert {row["game_id"] for row in frozen["team_fetches"]} == {row["game_id"] for row in frozen["games"]}
    assert [row["doubleheader_number"] for row in frozen["games"][:2]] == [1, 2]
    assert len(frozen["games"][2]["segments"]) == 2


def test_frozen_exceptional_games_flow_through_source_normalization() -> None:
    frozen = json.loads(FROZEN_GAMES.read_text(encoding="utf-8"))
    fetches_by_game: dict[str, list[dict[str, object]]] = {}
    for fetch in frozen["team_fetches"]:
        fetches_by_game.setdefault(fetch["game_id"], []).append(fetch)
    normalized: list[dict[str, list[dict[str, object]]]] = []
    for offset, game in enumerate(frozen["games"]):
        selected = [row for row in frozen["canonical_batting_events"] if row["game_id"] == game["game_id"]]
        schedule, live, box = _source_shape_from_frozen(game, selected, 7001 + offset)
        artifacts = tuple({**_artifact(f"schedule-{fetch['requested_team_id']}"),
                           "request_scope": {"team_id": fetch["requested_team_id"]}}
                          for fetch in fetches_by_game[game["game_id"]])
        assert len(artifacts) == 2
        normalized.append(normalize_game(schedule, GameFetch(
            7001 + offset, artifacts, _artifact("live"), _artifact("box"), live, box)))

    assert len({rows["game"][0]["source_game_id"] for rows in normalized}) == 4
    assert [rows["game"][0]["doubleheader_number"] for rows in normalized[:2]] == [1, 2]
    assert normalized[2]["game"][0]["is_suspended"] is True
    assert normalized[2]["game"][0]["is_resumed"] is True
    selected_people = {stable_internal_id("person", "mlb_statsapi", value) for value in (101, 102)}
    selected_pas = [pa for rows in normalized for pa in rows["plate_appearance"]
                    if pa["person_id"] in selected_people]
    assert {field: sum(pa["outcome_counts"][field] for pa in selected_pas)
            for field in ("plate_appearances", "at_bats", "hits", "home_runs", "base_on_balls",
                          "strike_outs", "sac_flies", "total_bases")} == {
        "plate_appearances": 8, "at_bats": 5, "hits": 3, "home_runs": 1,
        "base_on_balls": 2, "strike_outs": 1, "sac_flies": 1, "total_bases": 7,
    }


def test_missing_at_bat_index_and_partial_final_feed_are_rejected() -> None:
    schedule, live, box = _payload()
    del live["liveData"]["plays"]["allPlays"][0]["about"]["atBatIndex"]
    with pytest.raises(IncompleteGamePayload, match="stable at-bat"):
        normalize_game(schedule, GameFetch(77, (), _artifact("live"), _artifact("box"), live, box))
    schedule, live, box = _payload()
    live["liveData"]["plays"]["allPlays"] = live["liveData"]["plays"]["allPlays"][:1]
    with pytest.raises(IncompleteGamePayload, match="reconciliation") as caught:
        normalize_game(schedule, GameFetch(77, (), _artifact("live"), _artifact("box"), live, box))
    assert {report["field"] for report in caught.value.reports} >= {"play_at_bats", "play_batters_faced"}


def test_unfinished_and_runner_only_events_do_not_become_plate_appearances() -> None:
    schedule, live, box = _payload(status="In Progress")
    live["gameData"]["status"]["abstractGameState"] = "Live"
    unfinished = deepcopy(live["liveData"]["plays"]["allPlays"][0]); unfinished["about"]["isComplete"] = False
    runner_only = deepcopy(live["liveData"]["plays"]["allPlays"][0]); runner_only["about"]["atBatIndex"] = 9; runner_only["result"]["eventType"] = "caught_stealing_2b"
    live["liveData"]["plays"]["allPlays"] = [unfinished, runner_only]
    rows = normalize_game(schedule, GameFetch(77, (), _artifact("live"), _artifact("box"), live, box))
    assert rows["plate_appearance"] == []
    assert rows["game"][0]["is_complete"] is False
    assert rows["game"][0]["is_partial"] is True
    assert rows["game"][0]["completion_status"] == "partial"


def test_schedule_declared_totals_window_and_team_are_validated() -> None:
    game = {"gamePk": 77, "teams": {"away": {"team": {"id": 20}}, "home": {"team": {"id": 10}}}}
    payload = {"totalGames": 1, "dates": [{"date": "2025-07-11", "totalGames": 1, "games": [game]}]}
    assert schedule_games(payload, expected_start=date(2025, 7, 1), expected_end=date(2025, 7, 31), team_id=10) == (game,)
    with pytest.raises(IncompleteGamePayload, match="declared 2 games"):
        schedule_games({**payload, "totalGames": 2})
    with pytest.raises(IncompleteGamePayload, match="outside the requested window"):
        schedule_games(payload, expected_start=date(2025, 8, 1))
    with pytest.raises(IncompleteGamePayload, match="requested team"):
        schedule_games(payload, team_id=30)


def test_cancelled_postponed_and_suspended_states_are_separate() -> None:
    for state, field in (("Cancelled", "is_cancelled"), ("Postponed", "is_postponed"), ("Suspended", "is_suspended")):
        schedule, live, _box = _payload(status=state)
        live["gameData"]["status"]["abstractGameState"] = "Preview"
        if field != "is_suspended":
            live["liveData"]["plays"]["allPlays"] = []
            box = {}
        else:
            _, _, box = _payload(status=state)
        rows = normalize_game(schedule, GameFetch(77, (), _artifact("live"), _artifact("box"), live, box))
        assert rows["game"][0][field] is True
        assert all(not rows["game"][0][name] for name in {"is_cancelled", "is_postponed", "is_suspended"} - {field})
    schedule, live, box = _payload(status="Suspended")
    rows = normalize_game(schedule, GameFetch(77, (), _artifact("live"), _artifact("box"), live, box))
    assert rows["game"][0]["is_complete"] is False


def test_deterministic_month_windows_honor_cutoff() -> None:
    assert schedule_windows(2025, date(2025, 2, 2)) == ((date(2025, 1, 1), date(2025, 1, 31)), (date(2025, 2, 1), date(2025, 2, 2)))
