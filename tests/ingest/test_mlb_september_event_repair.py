from copy import deepcopy
import json
from pathlib import Path

import pytest

from baseball_core.identity import stable_internal_id
from baseball_core.storage import ImmutableRawStore
from mlb_engine.statsapi_games import GameFetch, _event_counts, normalize_game, reconcile


ROOT = Path(__file__).resolve().parents[2] / "var/mlb-platform"
SNAPSHOT = "mlb-2025-2025-1169c36db6eb9484"
NON_AB_COUNTS = {
    "plate_appearances": 1,
    "at_bats": 0,
    "hits": 0,
    "home_runs": 0,
    "base_on_balls": 0,
    "strike_outs": 0,
    "sac_flies": 0,
    "total_bases": 0,
}


def _person(mlbam: int) -> str:
    return stable_internal_id("person", "mlb_statsapi", mlbam)


def _saved_game(pk: int) -> tuple[dict, GameFetch]:
    manifest = json.loads((ROOT / "mlb/snapshots" / SNAPSHOT / "manifest.json").read_text())
    store = ImmutableRawStore(ROOT)
    lineage = {
        row["kind"]: row
        for row in manifest["source_lineages"]
        if row.get("request_scope", {}).get("game_pk") == pk
    }
    incomplete = json.loads(
        (ROOT / "mlb/snapshots" / SNAPSHOT / "incomplete_games.json").read_text()
    )
    schedule_path = next(
        row["schedule_lineage"][0] for row in incomplete if row["game_pk"] == pk
    )
    schedule_artifact = store.load(schedule_path)
    schedule_payload = json.loads(store.read(schedule_artifact))
    schedule = next(
        game
        for day in schedule_payload["dates"]
        for game in day["games"]
        if game["gamePk"] == pk
    )
    live = json.loads(store.read(store.load(lineage["live"]["metadata_path"])))
    box = json.loads(store.read(store.load(lineage["boxscore"]["metadata_path"])))
    fetched = GameFetch(
        pk,
        ({"metadata_path": schedule_path},),
        lineage["live"],
        lineage["boxscore"],
        live,
        box,
    )
    return schedule, fetched


@pytest.mark.parametrize(
    "pk,pa_index,pitcher_mlbam,expected_pa,side,expected_team_ab",
    [
        (776272, 48, 663568, 65, "away", 30),
        (776474, 14, 571927, 77, "away", 36),
    ],
)
def test_saved_september_first_base_error_awards_are_non_ab(
    pk: int,
    pa_index: int,
    pitcher_mlbam: int,
    expected_pa: int,
    side: str,
    expected_team_ab: int,
) -> None:
    schedule, fetched = _saved_game(pk)
    rows = normalize_game(schedule, fetched)
    pa = next(
        row for row in rows["plate_appearance"] if row["plate_appearance_id"] == str(pa_index)
    )
    team = next(row for row in rows["team_game"] if row["side"] == side)

    assert len(rows["plate_appearance"]) == expected_pa
    assert pa["result_event_type"] == "field_error"
    assert pa["pitcher_person_id"] == _person(pitcher_mlbam)
    assert pa["outcome_counts"] == NON_AB_COUNTS
    assert team["at_bats"] == expected_team_ab
    assert reconcile(rows) == []


def _error_award(*, credit: str = "f_interference", shift_violation: bool = False) -> dict:
    play = {
        "result": {
            "eventType": "field_error",
            "description": "Description text must not determine scoring semantics.",
        },
        "matchup": {"batter": {"id": 101}},
        "runners": [
            {
                "movement": {
                    "originBase": None,
                    "start": None,
                    "end": "1B",
                    "isOut": False,
                },
                "details": {"runner": {"id": 101}},
                "credits": [{"credit": credit}],
            }
        ],
        "playEvents": [],
    }
    if shift_violation:
        play["playEvents"] = [
            {"details": {"violation": {"type": "defensive_shift"}}}
        ]
    return play


def test_exact_structured_credits_produce_non_ab_counts() -> None:
    interference = _error_award()
    shift = _error_award(
        credit="f_defensive_shift_violation_error", shift_violation=True
    )

    assert _event_counts("field_error", play=interference) == NON_AB_COUNTS
    assert _event_counts("field_error", play=shift) == NON_AB_COUNTS


@pytest.mark.parametrize(
    "attack",
    [
        "ordinary_error",
        "shift_without_violation",
        "credit_on_other_runner",
        "runner_has_origin",
        "runner_not_awarded_first",
        "runner_is_out",
        "description_only",
        "missing_batter_id",
        "malformed_runner_id",
    ],
)
def test_field_errors_remain_at_bats_without_complete_structured_award(attack: str) -> None:
    play = _error_award()
    runner = play["runners"][0]
    if attack == "ordinary_error":
        runner["credits"][0]["credit"] = "f_fielding_error"
    elif attack == "shift_without_violation":
        runner["credits"][0]["credit"] = "f_defensive_shift_violation_error"
    elif attack == "credit_on_other_runner":
        runner["details"]["runner"]["id"] = 102
    elif attack == "runner_has_origin":
        runner["movement"]["originBase"] = "1B"
    elif attack == "runner_not_awarded_first":
        runner["movement"]["end"] = "2B"
    elif attack == "runner_is_out":
        runner["movement"]["isOut"] = True
    elif attack == "description_only":
        runner["credits"] = []
        play["result"]["description"] = "Batter reaches on catcher interference."
    elif attack == "missing_batter_id":
        play["matchup"]["batter"].pop("id")
    else:
        runner["details"]["runner"]["id"] = True

    counts = _event_counts("field_error", play=deepcopy(play))
    assert counts is not None
    assert counts["plate_appearances"] == 1
    assert counts["at_bats"] == 1
