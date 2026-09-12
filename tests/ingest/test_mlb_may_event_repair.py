from copy import deepcopy
import json
from pathlib import Path

import pytest

from baseball_core.identity import stable_internal_id
from baseball_core.storage import ImmutableRawStore
from mlb_engine.statsapi_games import GameFetch, IncompleteGamePayload, _pitcher_charge, normalize_game, reconcile

ROOT = Path(__file__).resolve().parents[2] / "var/mlb-platform"
SNAPSHOT = "mlb-2025-2025-6dcdb3f58dd4a5f1"


def saved_game(pk):
    manifest = json.loads((ROOT / "mlb/snapshots" / SNAPSHOT / "manifest.json").read_text())
    store = ImmutableRawStore(ROOT)
    lineage = {row["kind"]: row for row in manifest["source_lineages"]
               if row.get("request_scope", {}).get("game_pk") == pk}
    incomplete = json.loads((ROOT / "mlb/snapshots" / SNAPSHOT / "incomplete_games.json").read_text())
    schedule_path = next(row["schedule_lineage"][0] for row in incomplete if row["game_pk"] == pk)
    schedule_artifact = store.load(schedule_path)
    schedule_payload = json.loads(store.read(schedule_artifact))
    schedule = next(game for day in schedule_payload["dates"] for game in day["games"] if game["gamePk"] == pk)
    live = json.loads(store.read(store.load(lineage["live"]["metadata_path"])))
    box = json.loads(store.read(store.load(lineage["boxscore"]["metadata_path"])))
    fetched = GameFetch(pk, ({"metadata_path": schedule_path},), lineage["live"], lineage["boxscore"], live, box)
    return schedule, fetched


@pytest.mark.parametrize("pk,expected", [(777721, 79), (777869, 70), (777876, 82)])
def test_saved_may_games_reconcile_without_manufactured_plate_appearances(pk, expected):
    schedule, fetched = saved_game(pk)
    rows = normalize_game(schedule, fetched)
    assert len(rows["plate_appearance"]) == expected
    assert reconcile(rows) == []
    if pk == 777876:
        assert all(row["plate_appearance_id"] != "38" for row in rows["plate_appearance"])
    else:
        index, pitcher = (55, 672282) if pk == 777721 else (53, 676395)
        pa = next(row for row in rows["plate_appearance"] if row["plate_appearance_id"] == str(index))
        assert pa["pitcher_person_id"] == stable_internal_id("person", "mlb_statsapi", pitcher)
        assert not pa.get("charged_pitcher_person_id")


@pytest.mark.parametrize("attack", ["reverse", "missing_index", "duplicate_identity", "wrong_final", "walk"])
def test_multiple_pitcher_changes_fail_closed_when_ambiguous(attack):
    _, fetched = saved_game(777721)
    play = deepcopy(next(p for p in fetched.live["liveData"]["plays"]["allPlays"] if p["about"]["atBatIndex"] == 55))
    changes = [event for event in play["playEvents"] if event.get("details", {}).get("eventType") == "pitching_substitution"]
    if attack == "reverse":
        changes[0]["index"], changes[-1]["index"] = changes[-1]["index"], changes[0]["index"]
    elif attack == "missing_index":
        changes[0].pop("index")
    elif attack == "duplicate_identity":
        changes[0]["player"] = deepcopy(changes[-1]["player"])
    elif attack == "wrong_final":
        changes[-1]["player"]["id"] = 999999
    else:
        play["result"]["eventType"] = "walk"
    with pytest.raises(IncompleteGamePayload, match="ambiguous multiple"):
        _pitcher_charge(play, matchup_pitcher_id=stable_internal_id("person", "mlb_statsapi", 672282),
                        prior_pitcher_id=stable_internal_id("person", "mlb_statsapi", 6669))
