from __future__ import annotations

from datetime import date
import hashlib
import json
import math
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import pytest

from baseball_core.storage import ImmutableRawStore
from milb_engine.statsapi_milb import normalize_game, schedule_games


_REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
_REAL_ROOT = _REPOSITORY_ROOT / "var/mlb-platform"
_REAL_SNAPSHOT = _REAL_ROOT / "milb/snapshots/milb-2024-2024-cd2b14ebcfd502b0"
_REAL_MANIFEST_SHA256 = (
    "8abc87617cf3387d7f4b66aa39fd4350cfc65552c319aa52e56ba34e7f9274fe"
)
_REAL_BINDINGS = {
    "schedule": {
        "metadata_path": (
            "raw/mlb_statsapi/2026/09/06/ec/"
            "ec20ffa3f7d2457a29aff6ffcbebbe9f2d1e595fc06b618f136eba181d9409c1."
            "13351ffe5570c769f4d4.json"
        ),
        "metadata_sha256": (
            "56221eb547630f8d2d0b099a57023d11c50fb2874567bb4e432ab9bff723c7bd"
        ),
        "payload_path": (
            "raw/mlb_statsapi/2026/09/06/ec/"
            "ec20ffa3f7d2457a29aff6ffcbebbe9f2d1e595fc06b618f136eba181d9409c1."
            "bin.gz"
        ),
        "payload_sha256": (
            "ec20ffa3f7d2457a29aff6ffcbebbe9f2d1e595fc06b618f136eba181d9409c1"
        ),
        "compressed_payload_sha256": (
            "d8a73a0b290a83b6f6a0c3f57d17073dfa87dd78ef01292da4c110ea7cae445e"
        ),
        "request_url": (
            "https://statsapi.mlb.com/api/v1/schedule?sportId=11&"
            "startDate=2024-03-01&endDate=2024-03-31&gameType=R%2CF%2CD%2CL%2CW"
        ),
        "request_scope": {
            "kind": "schedule",
            "season": 2024,
            "sport_id": 11,
            "start_date": "2024-03-01",
            "end_date": "2024-03-31",
        },
        "retrieved_at": "2026-09-06T08:04:32.956876Z",
    },
    "boxscore": {
        "metadata_path": (
            "raw/mlb_statsapi/2026/09/06/80/"
            "804e6ff2fe9f1a53fb1af23801b7cc7e8ab905a7e2de98c4d6e76b1b2fa259f7."
            "af0655aa9b3784f2a871.json"
        ),
        "metadata_sha256": (
            "b3390fc2b9cfa50c84c69939cd78caada86483139005e2bc1bb837fb23d512da"
        ),
        "payload_path": (
            "raw/mlb_statsapi/2026/09/06/80/"
            "804e6ff2fe9f1a53fb1af23801b7cc7e8ab905a7e2de98c4d6e76b1b2fa259f7."
            "bin.gz"
        ),
        "payload_sha256": (
            "804e6ff2fe9f1a53fb1af23801b7cc7e8ab905a7e2de98c4d6e76b1b2fa259f7"
        ),
        "compressed_payload_sha256": (
            "b336ac1bf611becda27cb34da937434d7ed8dfc3a551a80218973db4f699060d"
        ),
        "request_url": "https://statsapi.mlb.com/api/v1/game/752417/boxscore",
        "request_scope": {"kind": "boxscore", "game_pk": 752417},
        "retrieved_at": "2026-09-06T08:05:10.969753Z",
    },
}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _team_index() -> dict[str, dict[str, str]]:
    return {
        "10": {
            "team_id": "team-away",
            "source_team_id": "10",
            "organization_id": "org-away",
            "canonical_level": "Single-A",
        },
        "20": {
            "team_id": "team-home",
            "source_team_id": "20",
            "organization_id": "org-home",
            "canonical_level": "Single-A",
        },
    }


def _schedule(detailed_state: str, *, game_pk: int = 752417) -> dict[str, Any]:
    return {
        "gamePk": game_pk,
        "season": "2024",
        "officialDate": "2024-03-29",
        "gameType": "R",
        "status": {
            "abstractGameState": "Final",
            "detailedState": detailed_state,
        },
        "teams": {
            "away": {"team": {"id": 10}},
            "home": {"team": {"id": 20}},
        },
    }


def _no_stat_boxscore() -> dict[str, Any]:
    batting = {
        "atBats": 0,
        "hits": 0,
        "runs": 0,
        "homeRuns": 0,
        "baseOnBalls": 0,
        "strikeOuts": 0,
        "avg": ".000",
    }
    pitching = {
        "inningsPitched": "0.0",
        "battersFaced": 0,
        "hits": 0,
        "runs": 0,
        "earnedRuns": 0,
        "baseOnBalls": 0,
        "strikeOuts": 0,
        "homeRuns": 0,
        "era": "-.--",
        "whip": "-",
    }
    return {
        "teams": {
            "away": {
                "team": {"id": 10},
                "teamStats": {
                    "batting": dict(batting),
                    "pitching": dict(pitching),
                },
                "players": {},
            },
            "home": {
                "team": {"id": 20},
                "teamStats": {
                    "batting": dict(batting),
                    "pitching": dict(pitching),
                },
                "players": {},
            },
        },
    }


def _with_no_play_stat(
        source_scope: str, stat_group: str, source_field: str,
        source_value: object) -> dict[str, Any]:
    boxscore = _no_stat_boxscore()
    away = boxscore["teams"]["away"]
    if source_scope == "team":
        target = away["teamStats"][stat_group]
    elif source_scope == "player":
        away["players"]["ID999"] = {
            "person": {"id": 999},
            "stats": {stat_group: {}},
        }
        target = away["players"]["ID999"]["stats"][stat_group]
    else:  # pragma: no cover - closed parametrized source scope
        raise AssertionError(source_scope)
    target[source_field] = source_value
    return boxscore


def _normalize(detailed_state: str, boxscore: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    return normalize_game(
        _schedule(detailed_state),
        boxscore,
        team_index=_team_index(),
        artifact={"metadata_path": "fixture/no-play-rate-placeholder.json"},
    )


def _assert_no_play_conflict(
        rows: dict[str, list[dict[str, Any]]], *, detailed_state: str,
        source_scope: str, stat_group: str, source_field: str,
        source_value: object) -> None:
    assert len(rows["game"]) == 1
    game = rows["game"][0]
    assert game["source_status"] == detailed_state
    assert game["completion_status"] == "not_played"
    assert game["performance_status"] == "conflicting_source_evidence"
    assert game["is_complete"] is False
    assert game["is_partial"] is False
    assert game["is_no_play"] is True
    assert rows["team_game"] == []
    assert rows["player_game_batting"] == []
    assert rows["player_game_pitching"] == []
    assert rows["population"] == []
    assert len(rows["quarantine"]) == 2

    expected = {
        "side": "away",
        "source_scope": source_scope,
        "source_person_id": 999 if source_scope == "player" else None,
        "stat_group": stat_group,
        "source_field": source_field,
    }
    for quarantine in rows["quarantine"]:
        assert quarantine["reason"] == "contradictory_no_play_performance"
        assert quarantine["raw_artifact"] == "fixture/no-play-rate-placeholder.json"
        assert len(quarantine["conflicting_primitives"]) == 1
        conflict = quarantine["conflicting_primitives"][0]
        assert {key: conflict[key] for key in expected} == expected
        if isinstance(source_value, float) and not math.isfinite(source_value):
            assert isinstance(conflict["source_value"], float)
            assert math.isfinite(conflict["source_value"]) is False
        else:
            assert conflict["source_value"] == source_value


@pytest.mark.parametrize("detailed_state", ("Cancelled", "Postponed"))
def test_team_pitching_whip_single_dash_is_statless_no_play(
        detailed_state: str) -> None:
    rows = _normalize(detailed_state, _no_stat_boxscore())

    assert len(rows["game"]) == 1
    game = rows["game"][0]
    assert game["source_status"] == detailed_state
    assert game["completion_status"] == "not_played"
    assert game["performance_status"] == "not_played"
    assert game["is_complete"] is False
    assert game["is_partial"] is False
    assert game["is_no_play"] is True
    assert {(row["side"], row["team_id"]) for row in rows["team_game"]} == {
        ("away", "team-away"),
        ("home", "team-home"),
    }
    assert all(row["outcome_complete"] is False for row in rows["team_game"])
    assert rows["player_game_batting"] == []
    assert rows["player_game_pitching"] == []
    assert rows["population"] == []
    assert rows["quarantine"] == []


_DASH_OR_COUNTER_CONFLICT_CASES = (
    pytest.param("team", "batting", "hits", "-", id="team-counter-dash"),
    pytest.param("team", "batting", "hits", -1, id="team-counter-negative"),
    pytest.param("player", "pitching", "whip", "-", id="player-whip-dash"),
    pytest.param("team", "pitching", "unknownNoPlayField", "-", id="unknown-field-dash"),
    pytest.param("player", "pitching", "summary", "-", id="summary-dash"),
)


@pytest.mark.parametrize("detailed_state", ("Cancelled", "Postponed"))
@pytest.mark.parametrize(
    ("source_scope", "stat_group", "source_field", "source_value"),
    _DASH_OR_COUNTER_CONFLICT_CASES,
)
def test_no_play_dash_and_counter_values_outside_team_pitching_whip_quarantine(
        detailed_state: str, source_scope: str, stat_group: str,
        source_field: str, source_value: object) -> None:
    rows = _normalize(
        detailed_state,
        _with_no_play_stat(
            source_scope, stat_group, source_field, source_value),
    )

    _assert_no_play_conflict(
        rows,
        detailed_state=detailed_state,
        source_scope=source_scope,
        stat_group=stat_group,
        source_field=source_field,
        source_value=source_value,
    )


_INVALID_TEAM_PITCHING_WHIP_VALUES = (
    pytest.param(" - ", id="padded-dash"),
    pytest.param(-1, id="negative-integer"),
    pytest.param("-1.0", id="negative-string"),
    pytest.param("NaN", id="nan-string"),
    pytest.param("Infinity", id="infinity-string"),
    pytest.param(float("nan"), id="nan-float"),
    pytest.param(float("inf"), id="infinity-float"),
)


@pytest.mark.parametrize("detailed_state", ("Cancelled", "Postponed"))
@pytest.mark.parametrize("source_value", _INVALID_TEAM_PITCHING_WHIP_VALUES)
def test_team_pitching_whip_requires_the_exact_finite_no_stat_marker(
        detailed_state: str, source_value: object) -> None:
    rows = _normalize(
        detailed_state,
        _with_no_play_stat("team", "pitching", "whip", source_value),
    )

    _assert_no_play_conflict(
        rows,
        detailed_state=detailed_state,
        source_scope="team",
        stat_group="pitching",
        source_field="whip",
        source_value=source_value,
    )


def _require_real_evidence() -> None:
    required = [_REAL_SNAPSHOT / "manifest.json", _REAL_SNAPSHOT / "team.parquet"]
    for binding in _REAL_BINDINGS.values():
        required.extend((
            _REAL_ROOT / binding["metadata_path"],
            _REAL_ROOT / binding["payload_path"],
        ))
    if not all(path.is_file() for path in required):
        pytest.skip("immutable 2024 WHIP-placeholder evidence is not present")


def _load_real_payload(store: ImmutableRawStore, binding: dict[str, Any]) -> bytes:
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


def test_authenticated_752417_replay_accepts_only_team_whip_dash() -> None:
    _require_real_evidence()
    manifest_path = _REAL_SNAPSHOT / "manifest.json"
    assert _sha256(manifest_path) == _REAL_MANIFEST_SHA256
    manifest = json.loads(manifest_path.read_text())
    assert manifest["snapshot_id"] == "milb-2024-2024-cd2b14ebcfd502b0"
    assert manifest["provenance"] == "real"
    assert manifest["completeness_status"] == "incomplete"
    assert manifest["quarantine_count"] == 2

    lineages = {row["metadata_path"]: row for row in manifest["source_lineages"]}
    for kind, binding in _REAL_BINDINGS.items():
        lineage = lineages[binding["metadata_path"]]
        assert lineage["kind"] == kind
        assert lineage["payload_path"] == binding["payload_path"]
        assert lineage["payload_sha256"] == binding["payload_sha256"]
        assert lineage["request_scope"] == binding["request_scope"]
        assert lineage["request_url"] == binding["request_url"]
        assert lineage["retrieved_at"] == binding["retrieved_at"]

    team_artifact = next(
        artifact for artifact in manifest["artifacts"]
        if artifact.get("table") == "team")
    team_path = _REAL_ROOT / team_artifact["path"]
    assert team_artifact["row_count"] == 201
    assert _sha256(team_path) == team_artifact["sha256"]

    store = ImmutableRawStore(_REAL_ROOT)
    schedules = schedule_games(
        _load_real_payload(store, _REAL_BINDINGS["schedule"]),
        expected_start=date(2024, 3, 1),
        expected_end=date(2024, 3, 31),
        sport_id=11,
    )
    matching_schedules = [row for row in schedules if row.get("gamePk") == 752417]
    assert len(matching_schedules) == 1
    schedule = matching_schedules[0]
    assert schedule["officialDate"] == "2024-03-29"
    assert schedule["status"]["detailedState"] == "Cancelled"
    assert schedule["status"]["reason"] == "Wet Grounds"
    assert {schedule["teams"][side]["team"]["id"] for side in ("away", "home")} == {
        445,
        1960,
    }

    boxscore = json.loads(_load_real_payload(store, _REAL_BINDINGS["boxscore"]))
    for side in ("away", "home"):
        pitching = boxscore["teams"][side]["teamStats"]["pitching"]
        assert pitching["whip"] == "-"
        assert pitching["era"] == "-.--"
        assert pitching["inningsPitched"] == "0.0"
        assert {field: pitching[field] for field in (
            "battersFaced", "hits", "runs", "earnedRuns", "baseOnBalls",
            "strikeOuts", "homeRuns",
        )} == {
            "battersFaced": 0,
            "hits": 0,
            "runs": 0,
            "earnedRuns": 0,
            "baseOnBalls": 0,
            "strikeOuts": 0,
            "homeRuns": 0,
        }

    source_team_ids = {
        str(schedule["teams"][side]["team"]["id"])
        for side in ("away", "home")
    }
    team_index = {
        row["source_team_id"]: row
        for row in pq.read_table(team_path).to_pylist()
        if row["source_team_id"] in source_team_ids
    }
    assert set(team_index) == source_team_ids

    replay = normalize_game(
        schedule,
        boxscore,
        team_index=team_index,
        artifact={"metadata_path": _REAL_BINDINGS["boxscore"]["metadata_path"]},
    )
    assert len(replay["game"]) == 1
    game = replay["game"][0]
    assert game["source_status"] == "Cancelled"
    assert game["completion_status"] == "not_played"
    assert game["performance_status"] == "not_played"
    assert game["is_complete"] is False
    assert game["is_partial"] is False
    assert game["is_no_play"] is True
    assert len(replay["team_game"]) == 2
    assert all(row["outcome_complete"] is False for row in replay["team_game"])
    assert replay["player_game_batting"] == []
    assert replay["player_game_pitching"] == []
    assert replay["population"] == []
    assert replay["quarantine"] == []
