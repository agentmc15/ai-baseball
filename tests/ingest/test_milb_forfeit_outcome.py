from __future__ import annotations

from copy import deepcopy
from datetime import date
import hashlib
import json
from pathlib import Path

import pytest

from baseball_core.identity import stable_internal_id
from baseball_core.storage import ImmutableRawStore
from milb_engine.statsapi_milb import (
    IncompleteMilbPayload,
    normalize_game,
    resolve_schedule_lifecycles,
    schedule_games,
)
from test_milb import _game


_REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
_RAW_ROOT = _REPOSITORY_ROOT / "var/mlb-platform"
_BINDINGS = {
    "schedule": {
        "state_key": "schedule:2025:16:2025-07-01:2025-07-31",
        "metadata_path": "raw/mlb_statsapi/2026/09/06/86/862c2bb339688646fed225c76e3e2a6498e5a59ad086f68e15587d4a1d906d2b.c86e09607ffa9b5211cf.json",
        "metadata_sha256": "3017a0719924695749298c773dc25397ab6f2189a11c37da4632c6e5a6fdd0b9",
        "payload_sha256": "862c2bb339688646fed225c76e3e2a6498e5a59ad086f68e15587d4a1d906d2b",
        "compressed_payload_sha256": "c3ed9a6d42fa11461086c096318c71dff6a0be056f95fae95105af013879b4a3",
        "retrieved_at": "2026-09-06T01:01:54.506384Z",
        "request_url": "https://statsapi.mlb.com/api/v1/schedule?sportId=16&startDate=2025-07-01&endDate=2025-07-31&gameType=R%2CF%2CD%2CL%2CW",
        "request_scope": {"kind": "schedule", "season": 2025, "sport_id": 16,
                          "start_date": "2025-07-01", "end_date": "2025-07-31"},
    },
    "boxscore": {
        "state_key": "boxscore:812068",
        "metadata_path": "raw/mlb_statsapi/2026/09/06/59/59979bb5083102b8ae7064dac14904d107952b83dced5795bc04f67241db4b97.98dc2b6e661c923cf5b9.json",
        "metadata_sha256": "eb7628130b15f0c88cf92563ec3fc3de43931f646595a782adb88683f28db5fc",
        "payload_sha256": "59979bb5083102b8ae7064dac14904d107952b83dced5795bc04f67241db4b97",
        "compressed_payload_sha256": "abd397b3ea0e70155aa91e70e52f0ec0243234b1187234b6ea898924d1c27f55",
        "retrieved_at": "2026-09-06T05:38:19.583734Z",
        "request_url": "https://statsapi.mlb.com/api/v1/game/812068/boxscore",
        "request_scope": {"kind": "boxscore", "game_pk": 812068},
    },
}


def _authenticated_payloads() -> tuple[dict, dict, dict]:
    """Replay only the exact checkpointed metadata and immutable payload bytes."""
    state = json.loads((_RAW_ROOT / "ingest/milb/state.json").read_text())["requests"]
    store = ImmutableRawStore(_RAW_ROOT)
    payloads = {}
    references = {}
    for kind, expected in _BINDINGS.items():
        reference = state[expected["state_key"]]
        assert reference == {
            "metadata_path": expected["metadata_path"],
            "payload_sha256": expected["payload_sha256"],
            "request_scope": expected["request_scope"],
            "row_count": 869 if kind == "schedule" else 1,
            "source_revision": f"sha256:{expected['payload_sha256']}",
            "validated": True,
        }
        metadata_path = _RAW_ROOT / expected["metadata_path"]
        assert hashlib.sha256(metadata_path.read_bytes()).hexdigest() == expected["metadata_sha256"]
        artifact = store.load(expected["metadata_path"])
        assert artifact.payload_sha256 == expected["payload_sha256"]
        assert artifact.source_revision == f"sha256:{expected['payload_sha256']}"
        assert artifact.retrieved_at == expected["retrieved_at"]
        assert artifact.request_url == expected["request_url"]
        assert hashlib.sha256((_RAW_ROOT / artifact.payload_path).read_bytes()).hexdigest() == expected["compressed_payload_sha256"]
        payloads[kind] = store.read(artifact)
        references[kind] = reference
    schedules = schedule_games(payloads["schedule"], expected_start=date(2025, 7, 1),
                               expected_end=date(2025, 7, 31), sport_id=16)
    matches = [row for row in schedules if row.get("gamePk") == 812068]
    assert len(matches) == 1
    return deepcopy(matches[0]), json.loads(payloads["boxscore"]), references["schedule"]


def _team_index(schedule: dict) -> dict[str, dict]:
    result = {}
    for side in ("away", "home"):
        source_id = schedule["teams"][side]["team"]["id"]
        result[str(source_id)] = {
            "team_id": stable_internal_id("team", "mlb_statsapi", source_id),
            "source_team_id": str(source_id),
            "organization_id": stable_internal_id("org", "mlb_statsapi", source_id),
            "canonical_level": "DSL",
        }
    return result


def _normalize(schedule: dict, boxscore: dict):
    return normalize_game(schedule, boxscore, team_index=_team_index(schedule),
                          artifact={"metadata_path": _BINDINGS["boxscore"]["metadata_path"]})


def test_authenticated_812068_admits_reconciled_performance_without_inventing_result():
    schedule, boxscore, _reference = _authenticated_payloads()
    rows = _normalize(schedule, boxscore)
    game = rows["game"][0]

    assert schedule["gameGuid"] == "b207a814-aba6-4b65-81a3-b9a4090c8dec"
    assert schedule["teams"]["away"]["score"] == 7
    assert schedule["teams"]["away"]["isWinner"] is False
    assert schedule["teams"]["home"]["score"] == 5
    assert schedule["teams"]["home"]["isWinner"] is True
    assert game["source_status"] == "Forfeit"
    assert game["completion_status"] == "terminal_final"
    assert game["performance_status"] == "completed_on_field"
    assert game["official_result_basis"] == "administrative_forfeit"
    assert game["official_result_reason"] == "Ineligible"
    assert game["is_complete"] is True and game["is_partial"] is False
    assert not ({"score", "away_score", "home_score", "winner", "winner_team_id"} & game.keys())
    assert {row["side"]: (row["plate_appearances"], row["runs"], row["hits"])
            for row in rows["team_game"]} == {"away": (39, 7, 9), "home": (40, 5, 8)}
    assert len(rows["player_game_batting"]) == 19
    assert len(rows["player_game_pitching"]) == 8
    for side in ("away", "home"):
        team_id = _team_index(schedule)[str(schedule["teams"][side]["team"]["id"])]["team_id"]
        assert sum(row["outs"] for row in rows["player_game_pitching"] if row["team_id"] == team_id) == 27
        assert all(row["outcome_complete"] is True for row in rows["player_game_batting"]
                   if row["team_id"] == team_id)


@pytest.mark.parametrize(("field", "value"), [
    ("abstractGameState", "Live"),
    ("abstractGameCode", "L"),
    ("codedGameState", "F"),
    ("statusCode", "F"),
    ("reason", None),
])
def test_forfeit_requires_exact_typed_terminal_final_evidence(field, value):
    schedule, boxscore, _reference = _authenticated_payloads()
    schedule["status"][field] = value
    rows = _normalize(schedule, boxscore)
    assert rows["game"][0]["source_status"] == "Forfeit"
    assert rows["game"][0]["completion_status"] == "partial"
    assert rows["game"][0]["official_result_basis"] is None
    assert all(row["outcome_complete"] is False for row in rows["team_game"])


@pytest.mark.parametrize("winner", [None, 1])
def test_forfeit_requires_typed_single_schedule_winner(winner):
    schedule, boxscore, _reference = _authenticated_payloads()
    schedule["teams"]["home"]["isWinner"] = winner
    rows = _normalize(schedule, boxscore)
    assert rows["game"][0]["is_partial"] is True
    assert rows["game"][0]["official_result_reason"] is None


def test_terminal_forfeit_with_missing_box_fails_closed():
    schedule, _boxscore, _reference = _authenticated_payloads()
    with pytest.raises(IncompleteMilbPayload, match="lacks both boxscore team objects"):
        _normalize(schedule, {})


def test_terminal_forfeit_with_partial_mandatory_counts_fails_closed():
    schedule, boxscore, _reference = _authenticated_payloads()
    del boxscore["teams"]["home"]["teamStats"]["batting"]["hits"]
    with pytest.raises(IncompleteMilbPayload, match="mandatory home team batting"):
        _normalize(schedule, boxscore)


def test_terminal_forfeit_with_incoherent_player_totals_fails_closed():
    schedule, boxscore, _reference = _authenticated_payloads()
    batter = next(player for player in boxscore["teams"]["away"]["players"].values()
                  if player.get("stats", {}).get("batting"))
    batter["stats"]["batting"]["hits"] += 1
    with pytest.raises(IncompleteMilbPayload, match="unreconciled away batting hits"):
        _normalize(schedule, boxscore)


@pytest.mark.parametrize("identity", [999999, "623", None])
def test_terminal_forfeit_requires_typed_box_schedule_team_identity(identity):
    schedule, boxscore, _reference = _authenticated_payloads()
    boxscore["teams"]["away"]["team"]["id"] = identity
    with pytest.raises(IncompleteMilbPayload, match="boxscore away team|conflicts with schedule"):
        _normalize(schedule, boxscore)


def test_ordinary_final_behavior_remains_on_field_and_does_not_require_new_box_identity():
    schedule, boxscore = _game()
    rows = normalize_game(schedule, boxscore, team_index={
        str(source_id): {"team_id": f"team:{source_id}", "source_team_id": str(source_id),
                         "organization_id": f"org:{source_id}", "canonical_level": "High-A"}
        for source_id in (10, 20)
    }, artifact={})
    assert rows["game"][0]["completion_status"] == "terminal_final"
    assert rows["game"][0]["performance_status"] == "completed_on_field"
    assert rows["game"][0]["official_result_basis"] == "on_field"
    assert rows["game"][0]["official_result_reason"] is None


def test_no_play_behavior_remains_not_played_without_box_performance():
    schedule, _boxscore = _game()
    schedule["status"] = {"abstractGameState": "Final", "abstractGameCode": "F",
                          "codedGameState": "D", "statusCode": "D", "detailedState": "Cancelled"}
    rows = normalize_game(schedule, {}, team_index={
        str(source_id): {"team_id": f"team:{source_id}", "source_team_id": str(source_id),
                         "organization_id": f"org:{source_id}", "canonical_level": "High-A"}
        for source_id in (10, 20)
    }, artifact={})
    game = rows["game"][0]
    assert game["completion_status"] == game["performance_status"] == "not_played"
    assert game["official_result_basis"] is None and game["official_result_reason"] is None
    assert game["is_no_play"] is True and game["is_complete"] is False


def test_lifecycle_evidence_marks_only_typed_terminal_forfeit_as_played():
    final, _boxscore, reference = _authenticated_payloads()
    postponed = deepcopy(final)
    postponed["gameDate"] = "2025-07-03T15:00:00Z"
    postponed["status"] = {"abstractGameState": "Final", "abstractGameCode": "F",
                           "codedGameState": "D", "statusCode": "D", "detailedState": "Postponed"}
    postponed["rescheduleDate"] = final["gameDate"]
    final["rescheduledFrom"] = postponed["gameDate"]
    resolution = resolve_schedule_lifecycles(
        [(postponed, reference), (final, reference)],
        requested_end=date(2025, 7, 31), outcome_cutoff=date(2025, 12, 31),
    )
    assert resolution.selected[0].game == final
    assert [(row["status"], row["played_terminal"]) for row in resolution.evidence[0]["variants"]] == [
        ("Postponed", False), ("Forfeit", True)
    ]
