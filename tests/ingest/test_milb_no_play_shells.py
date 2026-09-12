from __future__ import annotations

from datetime import date, datetime, timezone
import hashlib
import json
import math
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pyarrow.parquet as pq
import pytest

from baseball_core.identity import stable_internal_id
from baseball_core.storage import ImmutableRawStore
from baseball_core.transport import HttpResponse, PolicyTransport, SourcePolicies
from milb_engine.ingest import run_milb_ingest
from milb_engine.period_aggregates import HITTING_PRIMITIVES, PITCHING_PRIMITIVES
from milb_engine.statsapi_milb import (
    StatsApiMilbClient,
    aggregate_player_seasons,
    normalize_game,
    schedule_games,
)


_REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
_REAL_ROOT = _REPOSITORY_ROOT / "var/mlb-platform"
_REAL_SNAPSHOT = _REAL_ROOT / "milb/snapshots/milb-2025-2025-7739fa586423c8a2"
_REAL_MANIFEST_SHA256 = "bd3186f1b6a6a926239562ef4d07b1af9778a9cbf4b0a22e25bd5dc5fd9065bc"
_REAL_GAME_ID = "game:mlb_statsapi:786622"
_REAL_ARTIFACTS = {
    "team": ("44ef04f3c8c98b239c711a4d0432eb6089e0e0e723d7110c6e750c33ce3f919f", 202),
    "game": ("5bbc61118b4922b74f41ce0a617bcf876817f8b25fbcfdcd290b841fc3258c23", 10_725),
    "team_game": ("030cd36142a868e8fcdb2286b3f882da4ed58c77ab3fbdfeec6349d1bb7c8fdd", 21_450),
    "player_game_batting": ("6e6a9aba3463b08e58c2df8cfda607e3d3156aef1f215edb327e9c0c6e7ddac3", 200_516),
    "player_game_pitching": ("b3e9d4249df463bf2a0b70a154487dbb3c799d232b194c0a9d1695eb80626713", 84_183),
    "player_season_batting": ("f50b87a7867e506bc0f3e65603f07fc3472194dde57241680f8097686ad42ac8", 5_274),
    "player_season_pitching": ("26d8fc0702ec4811fc25a4e0d51fad2a5aaf32f5b19a229d4c99237427c7a79d", 6_914),
    "population": ("936c0ead7e95111f1acb14a139a39ba4179be099da3a23a16d100a3f8e5ff713", 12_068),
}
_REAL_BINDINGS = {
    "schedule": {
        "metadata_path": "raw/mlb_statsapi/2026/09/06/c0/c057c5bc2c477e122e61393b7ae5edb8c6e0085a4fc063ee1fedb682458e0147.a913698fce7af54b0d19.json",
        "metadata_sha256": "a7a8bfa71061a6a0ea879944f7e7329a825e1d04dcae62ba1ce6571994d6e5fd",
        "payload_path": "raw/mlb_statsapi/2026/09/06/c0/c057c5bc2c477e122e61393b7ae5edb8c6e0085a4fc063ee1fedb682458e0147.bin.gz",
        "payload_sha256": "c057c5bc2c477e122e61393b7ae5edb8c6e0085a4fc063ee1fedb682458e0147",
        "compressed_payload_sha256": "c15499953309ce901cc222027e1227c4ccd239261b7395b08f593c14eef00a93",
        "retrieved_at": "2026-09-06T06:39:11.666204Z",
        "request_url": "https://statsapi.mlb.com/api/v1/schedule?sportId=14&startDate=2025-08-01&endDate=2025-08-31&gameType=R%2CF%2CD%2CL%2CW",
        "request_scope": {"kind": "schedule", "season": 2025, "sport_id": 14,
                          "start_date": "2025-08-01", "end_date": "2025-08-31"},
    },
    "boxscore": {
        "metadata_path": "raw/mlb_statsapi/2026/09/06/fd/fdeaefe2e425b33a4d8605b7cec744d087069f9cb4e7dd87f7a147ae762538b3.966524fd98999815eae5.json",
        "metadata_sha256": "ea5d6478705174de0a3c2430b50a285460753cebd86b7a2483e70b8d1c0ca756",
        "payload_path": "raw/mlb_statsapi/2026/09/06/fd/fdeaefe2e425b33a4d8605b7cec744d087069f9cb4e7dd87f7a147ae762538b3.bin.gz",
        "payload_sha256": "fdeaefe2e425b33a4d8605b7cec744d087069f9cb4e7dd87f7a147ae762538b3",
        "compressed_payload_sha256": "05ae9f1197f0edb32a9de3a02876fcbf50238d0194d2cbf33f383e8e5d8a8483",
        "retrieved_at": "2026-09-06T07:08:21.629198Z",
        "request_url": "https://statsapi.mlb.com/api/v1/game/786622/boxscore",
        "request_scope": {"kind": "boxscore", "game_pk": 786622},
    },
}

_BATTING_COLUMNS = (
    "plate_appearances", "at_bats", "runs", "hits", "doubles", "triples",
    "home_runs", "rbi", "base_on_balls", "strike_outs", "stolen_bases",
    "caught_stealing", "sac_flies", "sac_bunts", "total_bases",
)
_PITCHING_COLUMNS = (
    "outs", "batters_faced", "hits", "runs", "earned_runs",
    "base_on_balls", "strike_outs", "home_runs",
)

# These lists are the repository's recognized game-stat primitives.  The
# no-play detector must reject nonzero evidence from every one, not merely the
# subset currently projected into player-game output tables.
_RECOGNIZED_GAME_STAT_FIELDS = {
    "batting": HITTING_PRIMITIVES,
    "pitching": PITCHING_PRIMITIVES,
}
_UNEXPORTED_GAME_STAT_FIELD = "unexportedGameCounter"
_ALL_GAME_STAT_CONFLICT_CASES = tuple(
    pytest.param(
        detailed_state,
        source_scope,
        stat_group,
        source_field,
        # The pinned 786622 batting shells carry exactly gamesPlayed == 1.
        # Probe 2 here so the systematic conflict table stays outside that
        # authenticated, source-scoped carryover exception.
        2 if (source_scope, stat_group, source_field) == (
            "player", "batting", "gamesPlayed") else 1,
        id=f"{detailed_state.lower()}-{source_scope}-{stat_group}-{source_field}",
    )
    for detailed_state in ("Cancelled", "Postponed")
    for source_scope in ("team", "player")
    for stat_group, recognized_fields in _RECOGNIZED_GAME_STAT_FIELDS.items()
    for source_field in recognized_fields + (
        (_UNEXPORTED_GAME_STAT_FIELD,) if stat_group == "batting" else ())
)

_ADVERSARIAL_GAME_STAT_VALUES = (
    pytest.param("1", id="positive-numeric-string"),
    pytest.param("not-a-number", id="malformed-string"),
    pytest.param("NaN", id="nan-string"),
    pytest.param("Infinity", id="infinity-string"),
    pytest.param(float("nan"), id="nan-float"),
    pytest.param(float("inf"), id="infinity-float"),
    pytest.param({"unexpected": 1}, id="non-scalar"),
)
_MALFORMED_NO_PLAY_CONTAINER_BOUNDARIES = (
    "side_box",
    "teamStats",
    "players",
    "player",
    "stats",
    "team_batting",
    "team_pitching",
    "player_batting",
    "player_pitching",
)
_MALFORMED_NO_PLAY_ROOT_TEAMS_VALUES = (
    pytest.param(None, id="none"),
    pytest.param(
        [{"away": {"teamStats": {"batting": {"hits": 1}}}}],
        id="list-hidden-hits",
    ),
    pytest.param("not-a-team-mapping", id="string"),
    pytest.param(True, id="bool"),
    pytest.param(1, id="number"),
)
_NO_PLAY_ABSENT_OR_EMPTY_ROOT_TEAMS_SHAPES = (
    "missing_teams",
    "empty_teams",
)
_NO_PLAY_ABSENT_OR_EMPTY_CONTAINER_SHAPES = (
    "missing_side_box",
    "empty_side_box",
    "missing_teamStats",
    "empty_teamStats",
    "missing_players",
    "empty_players",
    "empty_player",
    "missing_player_stats",
    "empty_player_stats",
    "missing_batting_group",
    "empty_pitching_group",
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _team_index() -> dict[str, dict]:
    return {
        "10": {"team_id": "team-away", "source_team_id": "10",
               "organization_id": "org-away", "canonical_level": "Single-A"},
        "20": {"team_id": "team-home", "source_team_id": "20",
               "organization_id": "org-home", "canonical_level": "Single-A"},
    }


def _schedule(*, game_pk: int = 77, detailed_state: str = "Final") -> dict:
    abstract_state = "Final" if detailed_state in {"Final", "Cancelled", "Forfeit"} else "Preview"
    return {
        "gamePk": game_pk,
        "season": "2025",
        "officialDate": "2025-08-03",
        "gameType": "R",
        "sport": {"id": 14},
        "status": {"abstractGameState": abstract_state, "detailedState": detailed_state},
        "teams": {
            "away": {"team": {"id": 10}, "isWinner": False},
            "home": {"team": {"id": 20}, "isWinner": True},
        },
    }


def _batting_line(*, plate_appearances: int, at_bats: int, hits: int,
                  runs: int = 0, doubles: int = 0) -> dict:
    return {
        "plateAppearances": plate_appearances,
        "atBats": at_bats,
        "runs": runs,
        "hits": hits,
        "doubles": doubles,
        "triples": 0,
        "homeRuns": 0,
        "rbi": runs,
        "baseOnBalls": plate_appearances - at_bats,
        "strikeOuts": 1 if at_bats else 0,
        "stolenBases": 0,
        "caughtStealing": 0,
        "sacFlies": 0,
        "sacBunts": 0,
        "totalBases": hits + doubles,
    }


def _pitching_line(*, innings_pitched: str, batters_faced: int, hits: int,
                   runs: int = 0, base_on_balls: int = 0) -> dict:
    return {
        "inningsPitched": innings_pitched,
        "battersFaced": batters_faced,
        "hits": hits,
        "runs": runs,
        "earnedRuns": runs,
        "baseOnBalls": base_on_balls,
        "strikeOuts": 1 if batters_faced else 0,
        "homeRuns": 0,
    }


def _played_boxscore() -> dict:
    away_batting = _batting_line(plate_appearances=4, at_bats=3, hits=1, runs=1)
    home_batting = _batting_line(plate_appearances=3, at_bats=3, hits=1, doubles=1)
    away_pitching = _pitching_line(
        innings_pitched="1.0", batters_faced=4, hits=1, base_on_balls=1)
    home_pitching = _pitching_line(
        innings_pitched="1.0", batters_faced=4, hits=1, runs=1)
    return {"teams": {
        "away": {
            "team": {"id": 10},
            "teamStats": {"batting": away_batting, "pitching": away_pitching},
            "players": {
                "ID101": {"person": {"id": 101, "fullName": "Valid Batter"},
                          "stats": {"batting": away_batting}},
                "ID201": {"person": {"id": 201, "fullName": "Valid Pitcher"},
                          "stats": {"pitching": away_pitching}},
            },
        },
        "home": {
            "team": {"id": 20},
            "teamStats": {"batting": home_batting, "pitching": home_pitching},
            "players": {
                "ID102": {"person": {"id": 102, "fullName": "Home Batter"},
                          "stats": {"batting": home_batting}},
                "ID202": {"person": {"id": 202, "fullName": "Home Pitcher"},
                          "stats": {"pitching": home_pitching}},
            },
        },
    }}


def _zero_shell_boxscore() -> dict:
    zero_batting = _batting_line(plate_appearances=0, at_bats=0, hits=0)
    zero_pitching = _pitching_line(
        innings_pitched="0.0", batters_faced=0, hits=0)
    return {"teams": {
        "away": {
            "team": {"id": 10},
            "teamStats": {"batting": zero_batting, "pitching": zero_pitching},
            "players": {
                "ID101": {"person": {"id": 101, "fullName": "Valid Batter"},
                          "stats": {"batting": zero_batting}},
                "ID201": {"person": {"id": 201, "fullName": "Valid Pitcher"},
                          "stats": {"pitching": zero_pitching}},
                "ID998": {"person": {"id": 998, "fullName": "Shell Pitcher"},
                          "stats": {"pitching": zero_pitching}},
                "ID999": {"person": {"id": 999, "fullName": "Shell Batter"},
                          "stats": {"batting": zero_batting}},
                "ID1001": {"person": {"id": 1001, "fullName": "Lineup Only"},
                            "stats": {}},
            },
        },
        "home": {
            "team": {"id": 20},
            "teamStats": {"batting": zero_batting, "pitching": zero_pitching},
            "players": {
                "ID102": {"person": {"id": 102, "fullName": "Home Batter"},
                          "stats": {"batting": zero_batting}},
                "ID202": {"person": {"id": 202, "fullName": "Home Pitcher"},
                          "stats": {"pitching": zero_pitching}},
            },
        },
    }}


def _conflicting_no_play_boxscore(conflict_kind: str) -> dict:
    boxscore = _zero_shell_boxscore()
    if conflict_kind == "player_batting":
        target = boxscore["teams"]["away"]["players"]["ID999"]["stats"]
        target["batting"] = {**target["batting"], "plateAppearances": 1}
    elif conflict_kind == "player_pitching":
        target = boxscore["teams"]["away"]["players"]["ID998"]["stats"]
        target["pitching"] = {**target["pitching"], "inningsPitched": "0.1"}
    elif conflict_kind == "team_batting":
        target = boxscore["teams"]["away"]["teamStats"]
        target["batting"] = {**target["batting"], "plateAppearances": 1}
    elif conflict_kind == "team_pitching":
        target = boxscore["teams"]["away"]["teamStats"]
        target["pitching"] = {**target["pitching"], "battersFaced": 1}
    else:  # pragma: no cover - the parametrized test owns this closed fixture set
        raise AssertionError(conflict_kind)
    return boxscore


def _with_no_play_game_stat(
        source_scope: str, stat_group: str, source_field: str,
        source_value: object) -> dict:
    boxscore = _zero_shell_boxscore()
    if source_scope == "team":
        target = boxscore["teams"]["away"]["teamStats"]
    elif source_scope == "player":
        player_key = "ID999" if stat_group == "batting" else "ID998"
        target = boxscore["teams"]["away"]["players"][player_key]["stats"]
    else:  # pragma: no cover - parametrized cases own the closed scope set
        raise AssertionError(source_scope)
    target[stat_group] = {
        **target[stat_group],
        source_field: source_value,
    }
    return boxscore


def _no_play_player_key(side: str, stat_group: str) -> str:
    return {
        "away": {"batting": "ID999", "pitching": "ID998"},
        "home": {"batting": "ID102", "pitching": "ID202"},
    }[side][stat_group]


def _with_no_play_malformed_container(
        boundary: str, *, side: str) -> tuple[dict, dict]:
    """Embed a hidden hit behind one unsupported no-play container boundary."""
    boxscore = _zero_shell_boxscore()
    team_box = boxscore["teams"][side]

    if boundary == "side_box":
        value = [{"teamStats": {"batting": {"hits": 1}}}]
        boxscore["teams"][side] = value
        expected = {
            "side": side, "source_scope": "team", "source_person_id": None,
            "stat_group": None, "source_field": "side_box", "source_value": value,
        }
    elif boundary == "teamStats":
        value = [{"batting": {"hits": 1}}]
        team_box["teamStats"] = value
        expected = {
            "side": side, "source_scope": "team", "source_person_id": None,
            "stat_group": None, "source_field": "teamStats", "source_value": value,
        }
    elif boundary == "players":
        value = [{"person": {"id": 999}, "stats": {"batting": {"hits": 1}}}]
        team_box["players"] = value
        expected = {
            "side": side, "source_scope": "team", "source_person_id": None,
            "stat_group": None, "source_field": "players", "source_value": value,
        }
    elif boundary == "player":
        player_key = _no_play_player_key(side, "batting")
        value = [{"person": {"id": 999}, "stats": {"batting": {"hits": 1}}}]
        team_box["players"][player_key] = value
        expected = {
            "side": side, "source_scope": "player", "source_person_id": player_key,
            "stat_group": None, "source_field": "player", "source_value": value,
        }
    elif boundary == "stats":
        player_key = _no_play_player_key(side, "batting")
        player = team_box["players"][player_key]
        value = [{"batting": {"hits": 1}}]
        player["stats"] = value
        expected = {
            "side": side, "source_scope": "player",
            "source_person_id": player["person"]["id"], "stat_group": None,
            "source_field": "stats", "source_value": value,
        }
    elif boundary.startswith(("team_", "player_")):
        source_scope, stat_group = boundary.split("_", maxsplit=1)
        if source_scope == "team":
            target = team_box["teamStats"]
            source_person_id = None
        else:
            player_key = _no_play_player_key(side, stat_group)
            player = team_box["players"][player_key]
            target = player["stats"]
            source_person_id = player["person"]["id"]
        value = [{"hits": 1}]
        target[stat_group] = value
        expected = {
            "side": side, "source_scope": source_scope,
            "source_person_id": source_person_id, "stat_group": stat_group,
            "source_field": stat_group, "source_value": value,
        }
    else:  # pragma: no cover - parametrized cases own this closed boundary set
        raise AssertionError(boundary)
    return boxscore, expected


def _with_no_play_root_teams_container(value: object) -> tuple[dict, dict]:
    """Embed a hidden hit behind the root boxscore teams boundary."""
    boxscore = _zero_shell_boxscore()
    boxscore["teams"] = value
    return boxscore, {
        "side": None, "source_scope": "boxscore", "source_person_id": None,
        "stat_group": None, "source_field": "teams", "source_value": value,
    }


def _with_no_play_absent_or_empty_root_teams(shape: str) -> dict:
    boxscore = _zero_shell_boxscore()
    if shape == "missing_teams":
        boxscore.pop("teams")
    elif shape == "empty_teams":
        boxscore["teams"] = {}
    else:  # pragma: no cover - parametrized cases own this closed shape set
        raise AssertionError(shape)
    return boxscore


def _with_no_play_absent_or_empty_container(shape: str) -> dict:
    boxscore = _zero_shell_boxscore()
    away = boxscore["teams"]["away"]
    if shape == "missing_side_box":
        boxscore["teams"].pop("away")
    elif shape == "empty_side_box":
        boxscore["teams"]["away"] = {}
    elif shape == "missing_teamStats":
        away.pop("teamStats")
    elif shape == "empty_teamStats":
        away["teamStats"] = {}
    elif shape == "missing_players":
        away.pop("players")
    elif shape == "empty_players":
        away["players"] = {}
    elif shape == "empty_player":
        away["players"]["ID999"] = {}
    elif shape == "missing_player_stats":
        away["players"]["ID999"].pop("stats")
    elif shape == "empty_player_stats":
        away["players"]["ID999"]["stats"] = {}
    elif shape == "missing_batting_group":
        away["teamStats"].pop("batting")
    elif shape == "empty_pitching_group":
        away["players"]["ID998"]["stats"]["pitching"] = {}
    else:  # pragma: no cover - parametrized cases own this closed shape set
        raise AssertionError(shape)
    return boxscore


def _assert_no_play_conflict(
        rows: dict[str, list[dict]], *, detailed_state: str,
        expected_conflict: dict) -> None:
    assert len(rows["game"]) == 1
    assert rows["game"][0]["source_status"] == detailed_state
    assert rows["game"][0]["completion_status"] == "not_played"
    assert rows["game"][0]["performance_status"] == "conflicting_source_evidence"
    assert rows["game"][0]["is_complete"] is False
    assert rows["game"][0]["is_partial"] is False
    assert rows["game"][0]["is_no_play"] is True
    assert rows["team_game"] == []
    assert rows["player_game_batting"] == []
    assert rows["player_game_pitching"] == []
    assert rows["population"] == []
    assert len(rows["quarantine"]) == 2
    assert all(
        row["reason"] == "contradictory_no_play_performance"
        and row["source_status"] == detailed_state
        and row["raw_artifact"] == "fixture/no-play-boxscore.json"
        and row["conflicting_primitives"] == [expected_conflict]
        for row in rows["quarantine"]
    )


def _normalize(schedule: dict, boxscore: dict) -> dict[str, list[dict]]:
    return normalize_game(
        schedule,
        boxscore,
        team_index=_team_index(),
        artifact={"metadata_path": "fixture/no-play-boxscore.json"},
    )


@pytest.mark.parametrize("detailed_state", ["Cancelled", "Postponed"])
def test_populated_no_play_box_preserves_schedule_teams_without_player_claims(
        detailed_state: str) -> None:
    rows = _normalize(
        _schedule(game_pk=78, detailed_state=detailed_state),
        _zero_shell_boxscore(),
    )

    assert rows["game"] == [{
        "source_id": "mlb_statsapi",
        "source_game_id": "78",
        "game_id": "game:mlb_statsapi:78",
        "season": 2025,
        "official_date": "2025-08-03",
        "game_type": "R",
        "source_status": detailed_state,
        "completion_status": "not_played",
        "performance_status": "not_played",
        "official_result_basis": None,
        "official_result_reason": None,
        "is_complete": False,
        "is_partial": False,
        "is_no_play": True,
        "away_team_id": "team-away",
        "home_team_id": "team-home",
        "raw_artifact": "fixture/no-play-boxscore.json",
    }]
    assert {(row["side"], row["team_id"], row["organization_id"], row["level_id"])
            for row in rows["team_game"]} == {
        ("away", "team-away", "org-away", "Single-A"),
        ("home", "team-home", "org-home", "Single-A"),
    }
    assert all(row["outcome_complete"] is False for row in rows["team_game"])
    assert all(row[field] == 0 for row in rows["team_game"]
               for field in (*_BATTING_COLUMNS, "team_pitching_earned_runs"))
    assert rows["player_game_batting"] == []
    assert rows["player_game_pitching"] == []
    assert rows["population"] == []
    assert rows["quarantine"] == []


@pytest.mark.parametrize("detailed_state", ["Cancelled", "Postponed"])
@pytest.mark.parametrize(("conflict_kind", "expected_conflict"), [
    ("player_batting", {
        "side": "away", "source_scope": "player", "source_person_id": 999,
        "stat_group": "batting", "source_field": "plateAppearances", "source_value": 1,
    }),
    ("player_pitching", {
        "side": "away", "source_scope": "player", "source_person_id": 998,
        "stat_group": "pitching", "source_field": "inningsPitched", "source_value": "0.1",
    }),
    ("team_batting", {
        "side": "away", "source_scope": "team", "source_person_id": None,
        "stat_group": "batting", "source_field": "plateAppearances", "source_value": 1,
    }),
    ("team_pitching", {
        "side": "away", "source_scope": "team", "source_person_id": None,
        "stat_group": "pitching", "source_field": "battersFaced", "source_value": 1,
    }),
])
def test_no_play_positive_primitives_are_quarantined_without_accepted_performance(
        detailed_state: str, conflict_kind: str, expected_conflict: dict) -> None:
    rows = _normalize(
        _schedule(game_pk=79, detailed_state=detailed_state),
        _conflicting_no_play_boxscore(conflict_kind),
    )

    assert len(rows["game"]) == 1
    assert rows["game"][0]["source_status"] == detailed_state
    assert rows["game"][0]["completion_status"] == "not_played"
    assert rows["game"][0]["performance_status"] == "conflicting_source_evidence"
    assert rows["game"][0]["is_complete"] is False
    assert rows["game"][0]["is_partial"] is False
    assert rows["game"][0]["is_no_play"] is True
    assert rows["team_game"] == []
    assert rows["player_game_batting"] == []
    assert rows["player_game_pitching"] == []
    assert rows["population"] == []
    assert {row["team_id"] for row in rows["quarantine"]} == {
        "team-away", "team-home"}
    assert all(
        row["reason"] == "contradictory_no_play_performance"
        and row["source_status"] == detailed_state
        and row["raw_artifact"] == "fixture/no-play-boxscore.json"
        and row["conflicting_primitives"] == [expected_conflict]
        for row in rows["quarantine"]
    )


@pytest.mark.parametrize(
    ("detailed_state", "source_scope", "stat_group", "source_field", "source_value"),
    _ALL_GAME_STAT_CONFLICT_CASES,
)
def test_all_game_stat_conflicts(
        detailed_state: str, source_scope: str, stat_group: str,
        source_field: str, source_value: int) -> None:
    """All recognized and unexported nonzero game fields fail closed."""
    rows = _normalize(
        _schedule(game_pk=80, detailed_state=detailed_state),
        _with_no_play_game_stat(
            source_scope, stat_group, source_field, source_value),
    )
    expected_conflict = {
        "side": "away",
        "source_scope": source_scope,
        "source_person_id": (
            None if source_scope == "team"
            else 999 if stat_group == "batting" else 998
        ),
        "stat_group": stat_group,
        "source_field": source_field,
        "source_value": source_value,
    }

    assert len(rows["game"]) == 1
    assert rows["game"][0]["source_status"] == detailed_state
    assert rows["game"][0]["completion_status"] == "not_played"
    assert rows["game"][0]["performance_status"] == "conflicting_source_evidence"
    assert rows["game"][0]["is_complete"] is False
    assert rows["game"][0]["is_partial"] is False
    assert rows["game"][0]["is_no_play"] is True
    assert rows["team_game"] == []
    assert rows["player_game_batting"] == []
    assert rows["player_game_pitching"] == []
    assert rows["population"] == []
    assert len(rows["quarantine"]) == 2
    assert all(
        row["reason"] == "contradictory_no_play_performance"
        and row["source_status"] == detailed_state
        and row["raw_artifact"] == "fixture/no-play-boxscore.json"
        and row["conflicting_primitives"] == [expected_conflict]
        for row in rows["quarantine"]
    )


@pytest.mark.parametrize("detailed_state", ["Cancelled", "Postponed"])
def test_no_play_shell_accepts_pinned_carryover_markers(
        detailed_state: str) -> None:
    """Accept the zero/carryover markers authenticated for game 786622."""
    boxscore = _zero_shell_boxscore()
    away = boxscore["teams"]["away"]
    away["teamStats"]["batting"] = {
        **away["teamStats"]["batting"],
        "avg": ".219",
        "obp": ".306",
        "ops": ".623",
        "slg": ".317",
        "futureZero": 0,
        "futureMissing": None,
        "futurePlaceholder": ".---",
    }
    away["teamStats"]["pitching"] = {
        **away["teamStats"]["pitching"],
        "era": "3.75",
        "whip": "1.31",
        "zeroPlaceholder": "-.--",
    }
    batter = away["players"]["ID999"]
    batter["stats"]["batting"] = {
        **batter["stats"]["batting"],
        "gamesPlayed": 1,
        "summary": "0-0",
    }
    pitcher = away["players"]["ID998"]
    pitcher["stats"]["pitching"] = {
        **pitcher["stats"]["pitching"],
        "summary": "0.0 IP, 0 ER, 0 K, 0 BB",
    }
    # Season totals are intentionally outside the detector's game-stat scope.
    batter["seasonStats"] = {"batting": {"hits": 999}}

    rows = _normalize(
        _schedule(game_pk=81, detailed_state=detailed_state), boxscore)

    assert rows["game"][0]["completion_status"] == "not_played"
    assert rows["game"][0]["performance_status"] == "not_played"
    assert rows["game"][0]["is_no_play"] is True
    assert len(rows["team_game"]) == 2
    assert rows["player_game_batting"] == []
    assert rows["player_game_pitching"] == []
    assert rows["population"] == []
    assert rows["quarantine"] == []


@pytest.mark.parametrize("source_value", _ADVERSARIAL_GAME_STAT_VALUES)
def test_no_play_nonzero_malformed_or_nonfinite_game_stats_are_quarantined(
        source_value: object) -> None:
    rows = _normalize(
        _schedule(game_pk=82, detailed_state="Cancelled"),
        _with_no_play_game_stat(
            "team", "batting", _UNEXPORTED_GAME_STAT_FIELD, source_value),
    )

    assert rows["game"][0]["performance_status"] == "conflicting_source_evidence"
    assert rows["team_game"] == []
    assert rows["player_game_batting"] == []
    assert rows["player_game_pitching"] == []
    assert rows["population"] == []
    assert len(rows["quarantine"]) == 2
    for quarantine in rows["quarantine"]:
        assert quarantine["reason"] == "contradictory_no_play_performance"
        assert len(quarantine["conflicting_primitives"]) == 1
        conflict = quarantine["conflicting_primitives"][0]
        assert {
            key: conflict[key]
            for key in ("side", "source_scope", "source_person_id", "stat_group", "source_field")
        } == {
            "side": "away",
            "source_scope": "team",
            "source_person_id": None,
            "stat_group": "batting",
            "source_field": _UNEXPORTED_GAME_STAT_FIELD,
        }
        observed_value = conflict["source_value"]
        if isinstance(source_value, float):
            assert isinstance(observed_value, float)
            assert math.isfinite(observed_value) is False
        else:
            assert observed_value == source_value


@pytest.mark.parametrize("detailed_state", ("Cancelled", "Postponed"))
@pytest.mark.parametrize("side", ("away", "home"))
@pytest.mark.parametrize("boundary", _MALFORMED_NO_PLAY_CONTAINER_BOUNDARIES)
def test_no_play_malformed_containers(
        detailed_state: str, side: str, boundary: str) -> None:
    """Present malformed boundaries fail closed without inspecting hidden stats."""
    boxscore, expected_conflict = _with_no_play_malformed_container(
        boundary, side=side)
    rows = _normalize(
        _schedule(game_pk=83, detailed_state=detailed_state), boxscore)

    _assert_no_play_conflict(
        rows, detailed_state=detailed_state, expected_conflict=expected_conflict)


@pytest.mark.parametrize("detailed_state", ("Cancelled", "Postponed"))
@pytest.mark.parametrize("shape", _NO_PLAY_ABSENT_OR_EMPTY_CONTAINER_SHAPES)
def test_no_play_malformed_containers_preserve_absent_or_empty_controls(
        detailed_state: str, shape: str) -> None:
    """Absent or empty optional shell shapes remain no-performance evidence."""
    rows = _normalize(
        _schedule(game_pk=84, detailed_state=detailed_state),
        _with_no_play_absent_or_empty_container(shape),
    )

    assert rows["game"][0]["source_status"] == detailed_state
    assert rows["game"][0]["completion_status"] == "not_played"
    assert rows["game"][0]["performance_status"] == "not_played"
    assert rows["game"][0]["is_complete"] is False
    assert rows["game"][0]["is_partial"] is False
    assert rows["game"][0]["is_no_play"] is True
    assert len(rows["team_game"]) == 2
    assert rows["player_game_batting"] == []
    assert rows["player_game_pitching"] == []
    assert rows["population"] == []
    assert rows["quarantine"] == []


@pytest.mark.parametrize("detailed_state", ("Cancelled", "Postponed"))
@pytest.mark.parametrize("source_value", _MALFORMED_NO_PLAY_ROOT_TEAMS_VALUES)
def test_no_play_root_teams_containers(
        detailed_state: str, source_value: object) -> None:
    """Present malformed root teams containers fail closed without recursion."""
    boxscore, expected_conflict = _with_no_play_root_teams_container(source_value)
    rows = _normalize(
        _schedule(game_pk=85, detailed_state=detailed_state), boxscore)

    _assert_no_play_conflict(
        rows, detailed_state=detailed_state, expected_conflict=expected_conflict)


@pytest.mark.parametrize("detailed_state", ("Cancelled", "Postponed"))
@pytest.mark.parametrize("shape", _NO_PLAY_ABSENT_OR_EMPTY_ROOT_TEAMS_SHAPES)
def test_no_play_root_teams_containers_preserve_missing_or_empty_controls(
        detailed_state: str, shape: str) -> None:
    """Absent and empty root teams remain intentionally statless no-play shapes."""
    rows = _normalize(
        _schedule(game_pk=86, detailed_state=detailed_state),
        _with_no_play_absent_or_empty_root_teams(shape),
    )

    assert rows["game"][0]["source_status"] == detailed_state
    assert rows["game"][0]["completion_status"] == "not_played"
    assert rows["game"][0]["performance_status"] == "not_played"
    assert rows["game"][0]["is_complete"] is False
    assert rows["game"][0]["is_partial"] is False
    assert rows["game"][0]["is_no_play"] is True
    assert len(rows["team_game"]) == 2
    assert rows["player_game_batting"] == []
    assert rows["player_game_pitching"] == []
    assert rows["population"] == []
    assert rows["quarantine"] == []


@pytest.mark.parametrize("result_kind", ["completed", "partial", "forfeit"])
def test_performance_games_keep_player_observations(result_kind: str) -> None:
    schedule = _schedule()
    if result_kind == "partial":
        schedule["status"] = {
            "abstractGameState": "Live", "detailedState": "In Progress"}
    elif result_kind == "forfeit":
        schedule["status"] = {
            "abstractGameCode": "F",
            "abstractGameState": "Final",
            "codedGameState": "R",
            "detailedState": "Forfeit",
            "statusCode": "RI",
            "reason": "Ineligible",
        }

    rows = _normalize(schedule, _played_boxscore())
    expected_complete = result_kind != "partial"
    expected_basis = ("administrative_forfeit" if result_kind == "forfeit"
                      else "on_field" if result_kind == "completed" else None)
    game = rows["game"][0]

    assert game["is_complete"] is expected_complete
    assert game["is_partial"] is (not expected_complete)
    assert game["is_no_play"] is False
    assert game["official_result_basis"] == expected_basis
    assert game["official_result_reason"] == (
        "Ineligible" if result_kind == "forfeit" else None)
    assert len(rows["player_game_batting"]) == 2
    assert len(rows["player_game_pitching"]) == 2
    assert len(rows["population"]) == 4
    assert sum(row["plate_appearances"] for row in rows["player_game_batting"]) == 7
    assert sum(row["outs"] for row in rows["player_game_pitching"]) == 6
    assert all(row["outcome_complete"] is expected_complete
               for table in ("player_game_batting", "player_game_pitching")
               for row in rows[table])


def test_cancelled_shell_cannot_poison_complete_annual_aggregation() -> None:
    played = _normalize(_schedule(game_pk=77), _played_boxscore())
    cancelled = _normalize(
        _schedule(game_pk=78, detailed_state="Cancelled"),
        _zero_shell_boxscore(),
    )

    cases = (
        ("batting", 101, 999, "plate_appearances", 4),
        ("pitching", 201, 998, "outs", 3),
    )
    for kind, valid_source_id, shell_source_id, total_field, expected_total in cases:
        table = f"player_game_{kind}"
        baseline = aggregate_player_seasons(played[table], kind=kind)
        combined = aggregate_player_seasons(
            [*played[table], *cancelled[table]], kind=kind)
        valid_person_id = stable_internal_id(
            "person", "mlb_statsapi", valid_source_id)
        shell_person_id = stable_internal_id(
            "person", "mlb_statsapi", shell_source_id)

        assert combined == baseline
        assert shell_person_id not in {row["person_id"] for row in combined}
        valid = next(row for row in combined if row["person_id"] == valid_person_id)
        assert valid[total_field] == expected_total
        assert valid["observed_game_count"] == valid["complete_game_count"] == 1
        assert valid["observed_games_complete"] is True
        assert valid["outcome_complete"] is True


class _NoPlayConflictNetwork:
    def __init__(self, boxscore: dict | None = None) -> None:
        self.urls: list[str] = []
        self.boxscore = boxscore if boxscore is not None else _played_boxscore()

    def request(self, method: str, url: str, *, headers: dict,
                timeout_seconds: float) -> HttpResponse:
        self.urls.append(url)
        if "/teams?" in url:
            query = parse_qs(urlparse(url).query)
            sport_id = int(query["sportId"][0])
            season = int(query["season"][0])
            body = {"totalItems": 2, "teams": [
                {"id": 10, "name": "Pine Foxes", "season": season,
                 "sport": {"id": sport_id, "name": "Single-A"},
                 "league": {"id": 100, "name": "Fixture League"},
                 "parentOrg": {"id": 1}},
                {"id": 20, "name": "Lake Owls", "season": season,
                 "sport": {"id": sport_id, "name": "Single-A"},
                 "league": {"id": 100, "name": "Fixture League"},
                 "parentOrg": {"id": 2}},
            ]}
        elif "/schedule?" in url:
            game = _schedule(game_pk=79, detailed_state="Cancelled")
            body = {"totalGames": 1, "dates": [{
                "date": game["officialDate"], "totalGames": 1, "games": [game],
            }]}
        elif url.endswith("/boxscore"):
            body = self.boxscore
        else:  # pragma: no cover - unexpected acquisition is itself a test failure
            raise AssertionError(url)
        payload = json.dumps(body, sort_keys=True).encode()
        return HttpResponse(
            200,
            {"content-type": "application/json", "etag": "portable-no-play-conflict",
             "content-length": str(len(payload))},
            payload,
            url,
        )


def test_no_play_conflict_reaches_ingest_quarantine_and_preserves_raw(
        tmp_path: Path) -> None:
    observed_on = datetime(2025, 8, 4, tzinfo=timezone.utc)
    network = _NoPlayConflictNetwork()
    store = ImmutableRawStore(tmp_path)
    transport = PolicyTransport(
        SourcePolicies.from_file(_REPOSITORY_ROOT / "config/sources.yaml"),
        store,
        network=network,
        now=lambda: observed_on,
        sleep=lambda _: None,
    )
    organizations = tmp_path / "accepted-organizations.json"
    organizations.write_text(json.dumps([
        {"organization_id": stable_internal_id("org", "mlb_statsapi", source_id)}
        for source_id in (1, 2)
    ]))

    manifest = run_milb_ingest(
        root=tmp_path,
        source_registry=_REPOSITORY_ROOT / "config/sources.yaml",
        seasons=[2025],
        cutoff=date(2025, 8, 3),
        sport_ids=[14],
        team_ids=[10, 20],
        start_date=date(2025, 8, 3),
        end_date=date(2025, 8, 3),
        include_rosters=False,
        organizations=organizations,
        _client=StatsApiMilbClient(transport),
    )

    assert manifest["completeness_status"] == "incomplete"
    assert manifest["incomplete_count"] == 0
    assert manifest["quarantine_count"] == 2
    assert manifest["counts"]["game"] == 1
    assert manifest["counts"]["team_game"] == 0
    assert manifest["counts"]["player_game_batting"] == 0
    assert manifest["counts"]["player_game_pitching"] == 0
    assert manifest["counts"]["population"] == 0

    game_path = next(
        tmp_path / row["path"] for row in manifest["artifacts"]
        if row.get("table") == "game")
    canonical_game = pq.read_table(game_path).to_pylist()
    assert len(canonical_game) == 1
    assert canonical_game[0]["completion_status"] == "not_played"
    assert canonical_game[0]["performance_status"] == "conflicting_source_evidence"
    assert canonical_game[0]["is_no_play"] is True

    quarantine_path = next(
        tmp_path / row["path"] for row in manifest["artifacts"]
        if row["path"].endswith("quarantine.json"))
    quarantine = json.loads(quarantine_path.read_text())
    assert len(quarantine) == 2
    assert {row["reason"] for row in quarantine} == {
        "contradictory_no_play_performance"}
    assert {row["team_id"] for row in quarantine} == {
        stable_internal_id("team", "mlb_statsapi", 10),
        stable_internal_id("team", "mlb_statsapi", 20),
    }
    raw_artifact = quarantine[0]["raw_artifact"]
    assert all(row["raw_artifact"] == raw_artifact for row in quarantine)
    artifact = store.load(raw_artifact)
    raw_box = json.loads(store.read(artifact))
    assert raw_box["teams"]["away"]["teamStats"]["batting"]["plateAppearances"] == 4
    assert any(
        row["kind"] == "boxscore" and row["metadata_path"] == raw_artifact
        for row in manifest["source_lineages"])

    coverage_path = next(
        tmp_path / row["path"] for row in manifest["artifacts"]
        if row["path"].endswith("coverage.json"))
    relevant_coverage = [
        row for row in json.loads(coverage_path.read_text())
        if row["organization_id"] is not None
    ]
    assert len(relevant_coverage) == 2
    assert all(
        row["state"] == "partial"
        and row["reason"] == "incomplete_game_roster_or_identity_evidence"
        and row["quarantine_count"] == 1
        and row["observed_team_game_count"] == 0
        and row["season_outcome_complete"] is False
        for row in relevant_coverage
    )


def test_unexported_game_stat_conflict_reaches_ingest_gap(tmp_path: Path) -> None:
    """A new game-stat field blocks publication at the ingest boundary."""
    observed_on = datetime(2025, 8, 4, tzinfo=timezone.utc)
    network = _NoPlayConflictNetwork(_with_no_play_game_stat(
        "team", "batting", _UNEXPORTED_GAME_STAT_FIELD, 1))
    store = ImmutableRawStore(tmp_path)
    transport = PolicyTransport(
        SourcePolicies.from_file(_REPOSITORY_ROOT / "config/sources.yaml"),
        store,
        network=network,
        now=lambda: observed_on,
        sleep=lambda _: None,
    )
    organizations = tmp_path / "accepted-organizations.json"
    organizations.write_text(json.dumps([
        {"organization_id": stable_internal_id("org", "mlb_statsapi", source_id)}
        for source_id in (1, 2)
    ]))

    manifest = run_milb_ingest(
        root=tmp_path,
        source_registry=_REPOSITORY_ROOT / "config/sources.yaml",
        seasons=[2025],
        cutoff=date(2025, 8, 3),
        sport_ids=[14],
        team_ids=[10, 20],
        start_date=date(2025, 8, 3),
        end_date=date(2025, 8, 3),
        include_rosters=False,
        organizations=organizations,
        _client=StatsApiMilbClient(transport),
    )

    assert manifest["completeness_status"] == "incomplete"
    assert manifest["incomplete_count"] == 0
    assert manifest["quarantine_count"] == 2
    assert manifest["counts"]["game"] == 1
    assert manifest["counts"]["team_game"] == 0
    assert manifest["counts"]["player_game_batting"] == 0
    assert manifest["counts"]["player_game_pitching"] == 0
    assert manifest["counts"]["population"] == 0

    game_path = next(
        tmp_path / row["path"] for row in manifest["artifacts"]
        if row.get("table") == "game")
    canonical_game = pq.read_table(game_path).to_pylist()
    assert canonical_game[0]["completion_status"] == "not_played"
    assert canonical_game[0]["performance_status"] == "conflicting_source_evidence"
    assert canonical_game[0]["is_no_play"] is True

    quarantine_path = next(
        tmp_path / row["path"] for row in manifest["artifacts"]
        if row["path"].endswith("quarantine.json"))
    quarantine = json.loads(quarantine_path.read_text())
    expected_conflict = {
        "side": "away",
        "source_scope": "team",
        "source_person_id": None,
        "stat_group": "batting",
        "source_field": _UNEXPORTED_GAME_STAT_FIELD,
        "source_value": 1,
    }
    assert len(quarantine) == 2
    assert all(
        row["reason"] == "contradictory_no_play_performance"
        and row["conflicting_primitives"] == [expected_conflict]
        for row in quarantine
    )
    raw_artifact = quarantine[0]["raw_artifact"]
    raw_box = json.loads(store.read(store.load(raw_artifact)))
    assert raw_box["teams"]["away"]["teamStats"]["batting"][
        _UNEXPORTED_GAME_STAT_FIELD] == 1

    coverage_path = next(
        tmp_path / row["path"] for row in manifest["artifacts"]
        if row["path"].endswith("coverage.json"))
    relevant_coverage = [
        row for row in json.loads(coverage_path.read_text())
        if row["organization_id"] is not None
    ]
    assert len(relevant_coverage) == 2
    assert all(
        row["state"] == "partial"
        and row["quarantine_count"] == 1
        and row["observed_team_game_count"] == 0
        and row["season_outcome_complete"] is False
        for row in relevant_coverage
    )


def test_no_play_malformed_containers_reach_ingest_gap(tmp_path: Path) -> None:
    """A hidden stat behind a malformed boundary blocks a clean snapshot."""
    observed_on = datetime(2025, 8, 4, tzinfo=timezone.utc)
    boxscore, expected_conflict = _with_no_play_malformed_container(
        "teamStats", side="away")
    network = _NoPlayConflictNetwork(boxscore)
    store = ImmutableRawStore(tmp_path)
    transport = PolicyTransport(
        SourcePolicies.from_file(_REPOSITORY_ROOT / "config/sources.yaml"),
        store,
        network=network,
        now=lambda: observed_on,
        sleep=lambda _: None,
    )
    organizations = tmp_path / "accepted-organizations.json"
    organizations.write_text(json.dumps([
        {"organization_id": stable_internal_id("org", "mlb_statsapi", source_id)}
        for source_id in (1, 2)
    ]))

    manifest = run_milb_ingest(
        root=tmp_path,
        source_registry=_REPOSITORY_ROOT / "config/sources.yaml",
        seasons=[2025],
        cutoff=date(2025, 8, 3),
        sport_ids=[14],
        team_ids=[10, 20],
        start_date=date(2025, 8, 3),
        end_date=date(2025, 8, 3),
        include_rosters=False,
        organizations=organizations,
        _client=StatsApiMilbClient(transport),
    )

    assert manifest["completeness_status"] == "incomplete"
    assert manifest["incomplete_count"] == 0
    assert manifest["quarantine_count"] == 2
    assert manifest["counts"]["game"] == 1
    assert manifest["counts"]["team_game"] == 0
    assert manifest["counts"]["player_game_batting"] == 0
    assert manifest["counts"]["player_game_pitching"] == 0
    assert manifest["counts"]["population"] == 0

    game_path = next(
        tmp_path / row["path"] for row in manifest["artifacts"]
        if row.get("table") == "game")
    canonical_game = pq.read_table(game_path).to_pylist()
    assert len(canonical_game) == 1
    assert canonical_game[0]["completion_status"] == "not_played"
    assert canonical_game[0]["performance_status"] == "conflicting_source_evidence"
    assert canonical_game[0]["is_complete"] is False
    assert canonical_game[0]["is_partial"] is False
    assert canonical_game[0]["is_no_play"] is True

    quarantine_path = next(
        tmp_path / row["path"] for row in manifest["artifacts"]
        if row["path"].endswith("quarantine.json"))
    quarantine = json.loads(quarantine_path.read_text())
    assert len(quarantine) == 2
    assert all(
        row["reason"] == "contradictory_no_play_performance"
        and row["conflicting_primitives"] == [expected_conflict]
        for row in quarantine
    )
    raw_artifact = quarantine[0]["raw_artifact"]
    assert all(row["raw_artifact"] == raw_artifact for row in quarantine)
    raw_box = json.loads(store.read(store.load(raw_artifact)))
    assert raw_box["teams"]["away"]["teamStats"] == expected_conflict["source_value"]
    assert any(
        row["kind"] == "boxscore" and row["metadata_path"] == raw_artifact
        for row in manifest["source_lineages"])

    coverage_path = next(
        tmp_path / row["path"] for row in manifest["artifacts"]
        if row["path"].endswith("coverage.json"))
    relevant_coverage = [
        row for row in json.loads(coverage_path.read_text())
        if row["organization_id"] is not None
    ]
    assert len(relevant_coverage) == 2
    assert all(
        row["state"] == "partial"
        and row["reason"] == "incomplete_game_roster_or_identity_evidence"
        and row["quarantine_count"] == 1
        and row["observed_team_game_count"] == 0
        and row["season_outcome_complete"] is False
        for row in relevant_coverage
    )


def test_no_play_root_teams_containers_reach_ingest_gap(tmp_path: Path) -> None:
    """A malformed root teams value cannot publish a clean no-play snapshot."""
    observed_on = datetime(2025, 8, 4, tzinfo=timezone.utc)
    boxscore, expected_conflict = _with_no_play_root_teams_container(
        [{"away": {"teamStats": {"batting": {"hits": 1}}}}])
    network = _NoPlayConflictNetwork(boxscore)
    store = ImmutableRawStore(tmp_path)
    transport = PolicyTransport(
        SourcePolicies.from_file(_REPOSITORY_ROOT / "config/sources.yaml"),
        store,
        network=network,
        now=lambda: observed_on,
        sleep=lambda _: None,
    )
    organizations = tmp_path / "accepted-organizations.json"
    organizations.write_text(json.dumps([
        {"organization_id": stable_internal_id("org", "mlb_statsapi", source_id)}
        for source_id in (1, 2)
    ]))

    manifest = run_milb_ingest(
        root=tmp_path,
        source_registry=_REPOSITORY_ROOT / "config/sources.yaml",
        seasons=[2025],
        cutoff=date(2025, 8, 3),
        sport_ids=[14],
        team_ids=[10, 20],
        start_date=date(2025, 8, 3),
        end_date=date(2025, 8, 3),
        include_rosters=False,
        organizations=organizations,
        _client=StatsApiMilbClient(transport),
    )

    assert manifest["completeness_status"] == "incomplete"
    assert manifest["incomplete_count"] == 0
    assert manifest["quarantine_count"] == 2
    assert manifest["counts"]["game"] == 1
    assert manifest["counts"]["team_game"] == 0
    assert manifest["counts"]["player_game_batting"] == 0
    assert manifest["counts"]["player_game_pitching"] == 0
    assert manifest["counts"]["population"] == 0

    game_path = next(
        tmp_path / row["path"] for row in manifest["artifacts"]
        if row.get("table") == "game")
    canonical_game = pq.read_table(game_path).to_pylist()
    assert canonical_game[0]["completion_status"] == "not_played"
    assert canonical_game[0]["performance_status"] == "conflicting_source_evidence"
    assert canonical_game[0]["is_no_play"] is True

    quarantine_path = next(
        tmp_path / row["path"] for row in manifest["artifacts"]
        if row["path"].endswith("quarantine.json"))
    quarantine = json.loads(quarantine_path.read_text())
    assert len(quarantine) == 2
    assert all(
        row["reason"] == "contradictory_no_play_performance"
        and row["conflicting_primitives"] == [expected_conflict]
        for row in quarantine
    )
    raw_artifact = quarantine[0]["raw_artifact"]
    assert all(row["raw_artifact"] == raw_artifact for row in quarantine)
    raw_box = json.loads(store.read(store.load(raw_artifact)))
    assert raw_box["teams"] == expected_conflict["source_value"]
    assert any(
        row["kind"] == "boxscore" and row["metadata_path"] == raw_artifact
        for row in manifest["source_lineages"])

    coverage_path = next(
        tmp_path / row["path"] for row in manifest["artifacts"]
        if row["path"].endswith("coverage.json"))
    relevant_coverage = [
        row for row in json.loads(coverage_path.read_text())
        if row["organization_id"] is not None
    ]
    assert len(relevant_coverage) == 2
    assert all(
        row["state"] == "partial"
        and row["reason"] == "incomplete_game_roster_or_identity_evidence"
        and row["quarantine_count"] == 1
        and row["observed_team_game_count"] == 0
        and row["season_outcome_complete"] is False
        for row in relevant_coverage
    )


def _require_real_evidence() -> None:
    required = [_REAL_SNAPSHOT / "manifest.json"]
    required.extend(_REAL_SNAPSHOT / f"{table}.parquet" for table in _REAL_ARTIFACTS)
    for binding in _REAL_BINDINGS.values():
        required.extend((
            _REAL_ROOT / binding["metadata_path"],
            _REAL_ROOT / binding["payload_path"],
        ))
    if not all(path.is_file() for path in required):
        pytest.skip("immutable 2025 no-play evidence is not present")


def _load_real_payload(store: ImmutableRawStore, binding: dict) -> bytes:
    metadata_path = _REAL_ROOT / binding["metadata_path"]
    payload_path = _REAL_ROOT / binding["payload_path"]
    assert _sha256(metadata_path) == binding["metadata_sha256"]
    assert _sha256(payload_path) == binding["compressed_payload_sha256"]
    artifact = store.load(binding["metadata_path"])
    assert artifact.payload_path == binding["payload_path"]
    assert artifact.payload_sha256 == binding["payload_sha256"]
    assert artifact.source_revision == f"sha256:{binding['payload_sha256']}"
    assert artifact.retrieved_at == binding["retrieved_at"]
    assert artifact.request_url == binding["request_url"]
    payload = store.read(artifact)
    assert hashlib.sha256(payload).hexdigest() == binding["payload_sha256"]
    return payload


def test_authenticated_786622_replay_excludes_the_preserved_no_play_shells() -> None:
    _require_real_evidence()
    manifest_path = _REAL_SNAPSHOT / "manifest.json"
    assert _sha256(manifest_path) == _REAL_MANIFEST_SHA256
    manifest = json.loads(manifest_path.read_text())
    assert manifest["snapshot_id"] == "milb-2025-2025-7739fa586423c8a2"
    assert manifest["provenance"] == "real"

    artifacts = {row.get("table"): row for row in manifest["artifacts"]}
    for table, (expected_sha256, expected_rows) in _REAL_ARTIFACTS.items():
        assert artifacts[table] == {
            "path": f"milb/snapshots/{manifest['snapshot_id']}/{table}.parquet",
            "row_count": expected_rows,
            "sha256": expected_sha256,
            "table": table,
        }
        assert _sha256(_REAL_SNAPSHOT / f"{table}.parquet") == expected_sha256

    lineages = {row["metadata_path"]: row for row in manifest["source_lineages"]}
    for kind, binding in _REAL_BINDINGS.items():
        lineage = lineages[binding["metadata_path"]]
        assert lineage["kind"] == kind
        assert lineage["payload_path"] == binding["payload_path"]
        assert lineage["payload_sha256"] == binding["payload_sha256"]
        assert lineage["request_scope"] == binding["request_scope"]
        assert lineage["request_url"] == binding["request_url"]
        assert lineage["retrieved_at"] == binding["retrieved_at"]

    stored_game = pq.read_table(
        _REAL_SNAPSHOT / "game.parquet",
        filters=[("game_id", "=", _REAL_GAME_ID)],
    ).to_pylist()
    stored_teams = pq.read_table(
        _REAL_SNAPSHOT / "team_game.parquet",
        filters=[("game_id", "=", _REAL_GAME_ID)],
    ).to_pylist()
    assert len(stored_game) == 1
    assert len(stored_teams) == 2
    assert stored_game[0]["source_status"] == "Cancelled"
    assert stored_game[0]["completion_status"] == "not_played"
    assert stored_game[0]["performance_status"] == "not_played"
    assert stored_game[0]["is_complete"] is False
    assert stored_game[0]["is_partial"] is False
    assert stored_game[0]["is_no_play"] is True

    for kind, expected_count, columns in (
        ("batting", 20, _BATTING_COLUMNS),
        ("pitching", 2, _PITCHING_COLUMNS),
    ):
        rows = pq.read_table(
            _REAL_SNAPSHOT / f"player_game_{kind}.parquet",
            filters=[("game_id", "=", _REAL_GAME_ID)],
        ).to_pylist()
        assert len(rows) == expected_count
        assert all(row["outcome_complete"] is False for row in rows)
        assert all(row[field] == 0 for row in rows for field in columns)
        season_keys = {
            (row["person_id"], row["team_id"], row["organization_id"],
             row["season"], row["level_id"])
            for row in rows
        }
        poisoned_seasons = [
            row for row in pq.read_table(
                _REAL_SNAPSHOT / f"player_season_{kind}.parquet").to_pylist()
            if (row["person_id"], row["team_id"], row["organization_id"],
                row["season"], row["level_id"]) in season_keys
        ]
        assert len(poisoned_seasons) == expected_count
        assert all(row["observed_games_complete"] is False
                   and row["outcome_complete"] is False
                   and row["season_outcome_complete"] is False
                   for row in poisoned_seasons)

    store = ImmutableRawStore(_REAL_ROOT)
    schedules = schedule_games(
        _load_real_payload(store, _REAL_BINDINGS["schedule"]),
        expected_start=date(2025, 8, 1),
        expected_end=date(2025, 8, 31),
        sport_id=14,
    )
    matching_schedules = [row for row in schedules if row.get("gamePk") == 786622]
    assert len(matching_schedules) == 1
    schedule = matching_schedules[0]
    assert schedule["status"] == {
        "abstractGameCode": "F",
        "abstractGameState": "Final",
        "codedGameState": "C",
        "detailedState": "Cancelled",
        "reason": "Rain",
        "startTimeTBD": False,
        "statusCode": "CR",
    }
    assert {schedule["teams"][side]["team"]["id"] for side in ("away", "home")} == {436, 3705}

    boxscore = json.loads(_load_real_payload(store, _REAL_BINDINGS["boxscore"]))
    raw_shell_counts = {
        kind: sum(
            isinstance(player.get("stats", {}).get(kind), dict)
            and bool(player["stats"][kind])
            for side in ("away", "home")
            for player in boxscore["teams"][side]["players"].values()
        )
        for kind in ("batting", "pitching")
    }
    assert raw_shell_counts == {"batting": 20, "pitching": 2}

    source_team_ids = {
        str(schedule["teams"][side]["team"]["id"])
        for side in ("away", "home")
    }
    real_teams = pq.read_table(_REAL_SNAPSHOT / "team.parquet").to_pylist()
    team_index = {
        row["source_team_id"]: row
        for row in real_teams
        if row["source_team_id"] in source_team_ids
    }
    assert set(team_index) == source_team_ids
    assert {row["canonical_level"] for row in team_index.values()} == {"Single-A"}

    replay = normalize_game(
        schedule,
        boxscore,
        team_index=team_index,
        artifact={"metadata_path": _REAL_BINDINGS["boxscore"]["metadata_path"]},
    )
    assert replay["game"] == stored_game
    assert sorted(replay["team_game"], key=lambda row: row["side"]) == sorted(
        stored_teams, key=lambda row: row["side"])
    assert replay["player_game_batting"] == []
    assert replay["player_game_pitching"] == []
    assert replay["population"] == []
    assert replay["quarantine"] == []
