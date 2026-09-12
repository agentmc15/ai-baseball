from copy import deepcopy
import json
from pathlib import Path

import pytest

from baseball_core.identity import stable_internal_id
from baseball_core.storage import ImmutableRawStore
from mlb_engine.statsapi_games import (
    GameFetch,
    IncompleteGamePayload,
    _pitcher_charge,
    normalize_game,
    reconcile,
)


ROOT = Path(__file__).resolve().parents[2] / "var/mlb-platform"
SNAPSHOT = "mlb-2025-2025-15acb67c172725dd"


def _person(mlbam: int) -> str:
    return stable_internal_id("person", "mlb_statsapi", mlbam)


def _saved_game() -> tuple[dict, GameFetch]:
    manifest = json.loads((ROOT / "mlb/snapshots" / SNAPSHOT / "manifest.json").read_text())
    store = ImmutableRawStore(ROOT)
    lineage = {
        row["kind"]: row
        for row in manifest["source_lineages"]
        if row.get("request_scope", {}).get("game_pk") == 776904
    }
    incomplete = json.loads(
        (ROOT / "mlb/snapshots" / SNAPSHOT / "incomplete_games.json").read_text()
    )
    schedule_path = next(
        row["schedule_lineage"][0] for row in incomplete if row["game_pk"] == 776904
    )
    schedule_artifact = store.load(schedule_path)
    schedule_payload = json.loads(store.read(schedule_artifact))
    schedule = next(
        game
        for day in schedule_payload["dates"]
        for game in day["games"]
        if game["gamePk"] == 776904
    )
    live = json.loads(store.read(store.load(lineage["live"]["metadata_path"])))
    box = json.loads(store.read(store.load(lineage["boxscore"]["metadata_path"])))
    fetched = GameFetch(
        776904,
        ({"metadata_path": schedule_path},),
        lineage["live"],
        lineage["boxscore"],
        live,
        box,
    )
    return schedule, fetched


def _multi_walk(
    substitutions: list[tuple[int, int, int, int]],
    *,
    event_type: str = "walk",
    terminal_count: tuple[int, int] = (4, 2),
) -> dict:
    return {
        "result": {"eventType": event_type},
        "count": {"balls": terminal_count[0], "strikes": terminal_count[1], "outs": 0},
        "playEvents": [
            {
                "index": index,
                "details": {"eventType": "pitching_substitution"},
                "count": {"balls": balls, "strikes": strikes, "outs": 0},
                "player": {"id": incoming},
            }
            for index, incoming, balls, strikes in substitutions
        ],
    }


def test_saved_august_walk_preserves_physical_pitcher_and_charges_halvorsen() -> None:
    schedule, fetched = _saved_game()
    rows = normalize_game(schedule, fetched)
    pa = next(row for row in rows["plate_appearance"] if row["plate_appearance_id"] == "72")

    assert len(rows["plate_appearance"]) == 76
    assert pa["pitcher_person_id"] == _person(699911)
    assert pa["charged_pitcher_person_id"] == _person(678020)
    assert pa["pitcher_charge_rule"] == "official_baseball_rules_2025_9.16(h)(1)"
    assert reconcile(rows) == []


def test_multiple_walk_changes_carry_responsibility_across_qualifying_counts() -> None:
    play = _multi_walk([(1, 202, 2, 0), (9, 203, 3, 2)])

    assert _pitcher_charge(
        play, matchup_pitcher_id=_person(203), prior_pitcher_id=_person(201)
    ) == (_person(201), "official_baseball_rules_2025_9.16(h)(1)")


def test_later_nonqualifying_count_transfers_walk_responsibility() -> None:
    play = _multi_walk([(1, 202, 2, 0), (9, 203, 2, 2)])

    assert _pitcher_charge(
        play, matchup_pitcher_id=_person(203), prior_pitcher_id=_person(201)
    ) == (_person(203), None)


@pytest.mark.parametrize(
    "attack",
    [
        "missing_prior",
        "malformed_terminal",
        "malformed_subcount",
        "decreasing_count",
        "reverse_indices",
        "missing_index",
        "duplicate_identity",
        "wrong_final",
        "intent_walk",
    ],
)
def test_multiple_walk_changes_fail_closed_when_charge_chain_is_invalid(attack: str) -> None:
    play = _multi_walk([(1, 202, 0, 0), (9, 203, 3, 2)])
    prior = _person(201)
    if attack == "missing_prior":
        play = _multi_walk([(1, 202, 2, 0), (9, 203, 3, 2)])
        prior = None
    elif attack == "malformed_terminal":
        play["count"]["strikes"] = 3
    elif attack == "malformed_subcount":
        play["playEvents"][0]["count"]["balls"] = 4
    elif attack == "decreasing_count":
        play = _multi_walk([(1, 202, 3, 1), (9, 203, 2, 2)])
    elif attack == "reverse_indices":
        play["playEvents"][0]["index"], play["playEvents"][1]["index"] = 9, 1
    elif attack == "missing_index":
        play["playEvents"][0].pop("index")
    elif attack == "duplicate_identity":
        play["playEvents"][0]["player"]["id"] = 203
    elif attack == "wrong_final":
        play["playEvents"][1]["player"]["id"] = 204
    else:
        play["result"]["eventType"] = "intent_walk"

    with pytest.raises(IncompleteGamePayload, match="ambiguous multiple"):
        _pitcher_charge(play, matchup_pitcher_id=_person(203), prior_pitcher_id=prior)


def test_malformed_may_walk_shape_remains_rejected() -> None:
    _, fetched = _saved_game()
    play = deepcopy(
        next(
            row
            for row in fetched.live["liveData"]["plays"]["allPlays"]
            if row["about"]["atBatIndex"] == 72
        )
    )
    play["count"]["strikes"] = 3

    with pytest.raises(IncompleteGamePayload, match="ambiguous multiple"):
        _pitcher_charge(
            play,
            matchup_pitcher_id=_person(699911),
            prior_pitcher_id=_person(680767),
        )
