from __future__ import annotations

from copy import deepcopy
import hashlib

import pytest
import pyarrow.parquet as pq

from baseball_core.identity import stable_internal_id
from mlb_engine.statsapi_games import (
    GameFetch,
    IncompleteGamePayload,
    _pitcher_charge,
    normalize_game,
    reconcile,
)
from mlb_engine.game_ingest import EXCEPTIONAL_PA_SERIALIZATION, _encoded
from tests.ingest.test_mlb import _artifact, _payload
from tests.ingest.test_mlb_workflow import Network, _client, _run


def _normalized(schedule, live, box):
    return normalize_game(
        schedule,
        GameFetch(77, (_artifact("schedule"),), _artifact("live"), _artifact("box"), live, box),
    )


def _substitution_play(*, event_type: str = "walk", balls: int = 3, strikes: int = 2,
                       incoming: int = 202) -> dict[str, object]:
    return {
        "result": {"eventType": event_type},
        "playEvents": [{
            "details": {"eventType": "pitching_substitution"},
            "count": {"balls": balls, "strikes": strikes},
            "player": {"id": incoming},
        }],
    }


def test_walkoff_wild_pitch_is_runner_only_but_strikeout_with_wild_pitch_remains_pa() -> None:
    schedule, live, box = _payload()
    terminal = deepcopy(live["liveData"]["plays"]["allPlays"][-1])
    terminal["about"]["atBatIndex"] = 4
    terminal["result"] = {"type": "atBat", "eventType": "wild_pitch"}
    terminal["count"] = {"balls": 3, "strikes": 1, "outs": 2}
    terminal["runners"] = [{"details": {"eventType": "wild_pitch"},
                            "movement": {"end": "score", "isOut": False}}]
    live["liveData"]["plays"]["allPlays"].append(terminal)
    rows = _normalized(schedule, live, box)
    assert len(rows["plate_appearance"]) == 3
    assert all(row["plate_appearance_id"] != "4" for row in rows["plate_appearance"])

    schedule, live, box = _payload()
    strikeout = live["liveData"]["plays"]["allPlays"][1]
    strikeout["runners"] = [{"details": {"eventType": "wild_pitch"},
                             "movement": {"end": "1B", "isOut": False}}]
    rows = _normalized(schedule, live, box)
    assert rows["plate_appearance"][1]["result_event_type"] == "strikeout"


def test_inherited_three_two_walk_preserves_matchup_and_charges_official_bf_to_departed_pitcher() -> None:
    schedule, live, box = _payload()
    plays = live["liveData"]["plays"]["allPlays"]
    plays[1]["result"]["eventType"] = "walk"
    plays[1]["matchup"]["pitcher"]["id"] = 202
    plays[1]["playEvents"] = _substitution_play()["playEvents"]
    plays[2]["matchup"]["pitcher"]["id"] = 202

    batting = box["teams"]["away"]["players"]["ID101"]["stats"]["batting"]
    batting.update({"plateAppearances": 3, "atBats": 2, "baseOnBalls": 1, "strikeOuts": 0})
    box["teams"]["away"]["teamStats"]["batting"] = dict(batting)
    old = box["teams"]["home"]["players"]["ID201"]
    old["stats"]["pitching"].update({"inningsPitched": "0.0", "battersFaced": 2,
                                      "baseOnBalls": 1, "strikeOuts": 0})
    box["teams"]["home"]["players"]["ID202"] = {
        "person": {"id": 202},
        "stats": {"pitching": {"inningsPitched": "0.2", "battersFaced": 1,
            "hits": 0, "runs": 0, "earnedRuns": 0, "baseOnBalls": 0,
            "strikeOuts": 0, "homeRuns": 0}},
    }

    rows = _normalized(schedule, live, box)
    pa = rows["plate_appearance"][1]
    assert pa["pitcher_person_id"] == stable_internal_id("person", "mlb_statsapi", 202)
    assert pa["charged_pitcher_person_id"] == stable_internal_id("person", "mlb_statsapi", 201)
    assert pa["pitcher_charge_rule"] == "official_baseball_rules_2025_9.16(h)(1)"
    assert "charged_pitcher_person_id" not in rows["plate_appearance"][0]


def test_pitcher_charge_rule_is_narrow_and_fails_closed_on_ambiguous_identity() -> None:
    old = stable_internal_id("person", "mlb_statsapi", 201)
    new = stable_internal_id("person", "mlb_statsapi", 202)
    assert _pitcher_charge(_substitution_play(balls=1, strikes=2),
                           matchup_pitcher_id=new, prior_pitcher_id=old) == (new, None)
    assert _pitcher_charge(_substitution_play(event_type="strikeout"),
                           matchup_pitcher_id=new, prior_pitcher_id=old) == (new, None)
    with pytest.raises(IncompleteGamePayload, match="outgoing pitcher identity"):
        _pitcher_charge(_substitution_play(), matchup_pitcher_id=new, prior_pitcher_id=None)
    multiple = _substitution_play()
    multiple["playEvents"].append(deepcopy(multiple["playEvents"][0]))
    with pytest.raises(IncompleteGamePayload, match="ambiguous multiple"):
        _pitcher_charge(multiple, matchup_pitcher_id=new, prior_pitcher_id=old)
    with pytest.raises(IncompleteGamePayload, match="matching incoming pitcher"):
        _pitcher_charge(_substitution_play(incoming=203),
                        matchup_pitcher_id=new, prior_pitcher_id=old)


def test_public_ingest_parquet_preserves_later_exceptional_pitcher_charge(tmp_path) -> None:
    network = Network()
    live, box = network.documents[1], network.documents[2]
    first = live["liveData"]["plays"]["allPlays"][0]
    inherited = deepcopy(first)
    inherited["about"].update({"atBatIndex": 1, "endTime": "2025-09-19T23:02:00Z"})
    inherited["result"]["eventType"] = "walk"
    inherited["matchup"]["pitcher"]["id"] = 202
    inherited["playEvents"] = _substitution_play()["playEvents"]
    successor = deepcopy(first)
    successor["about"].update({"atBatIndex": 2, "endTime": "2025-09-19T23:03:00Z"})
    successor["result"]["eventType"] = "field_out"
    successor["count"]["outs"] = 1
    successor["matchup"]["pitcher"]["id"] = 202
    live["liveData"]["plays"]["allPlays"] = [first, inherited, successor]

    batting = box["teams"]["away"]["players"]["ID101"]["stats"]["batting"]
    batting.update({"plateAppearances": 3, "atBats": 2, "baseOnBalls": 1})
    box["teams"]["away"]["teamStats"]["batting"] = dict(batting)
    old = box["teams"]["home"]["players"]["ID201"]["stats"]["pitching"]
    old.update({"inningsPitched": "0.0", "battersFaced": 2, "baseOnBalls": 1})
    box["teams"]["home"]["players"]["ID202"] = {
        "person": {"id": 202},
        "stats": {"pitching": {"inningsPitched": "0.1", "battersFaced": 1,
            "hits": 0, "runs": 0, "earnedRuns": 0, "baseOnBalls": 0,
            "strikeOuts": 0, "homeRuns": 0}},
    }

    manifest = _run(tmp_path, _client(tmp_path, network))
    artifact = next(row for row in manifest["artifacts"] if row.get("table") == "plate_appearance")
    rows = pq.read_table(tmp_path / artifact["path"]).to_pylist()
    ordinary, exceptional = rows[0], rows[1]
    assert ordinary["charged_pitcher_person_id"] is None
    assert ordinary["pitcher_charge_rule"] is None
    assert exceptional["pitcher_person_id"] == stable_internal_id("person", "mlb_statsapi", 202)
    assert exceptional["charged_pitcher_person_id"] == stable_internal_id("person", "mlb_statsapi", 201)
    assert exceptional["pitcher_charge_rule"] == "official_baseball_rules_2025_9.16(h)(1)"
    assert manifest["serialization_contract"] == EXCEPTIONAL_PA_SERIALIZATION

    persisted = {
        row["table"]: pq.read_table(tmp_path / row["path"]).to_pylist()
        for row in manifest["artifacts"] if row.get("table")
    }
    assert reconcile(persisted) == []

    legacy_records = deepcopy(persisted)
    for row in legacy_records["plate_appearance"]:
        if row.get("charged_pitcher_person_id") is None:
            row.pop("charged_pitcher_person_id")
        if row.get("pitcher_charge_rule") is None:
            row.pop("pitcher_charge_rule")
    legacy_input = {
        "records": legacy_records,
        "mismatch_reports": [],
        "incomplete_games": [],
        "request_scope": manifest["request_scope"],
        "source_lineage": sorted(row["metadata_path"] for row in manifest["source_lineages"]),
    }
    legacy_id = "mlb-2025-2025-" + hashlib.sha256(_encoded(legacy_input)).hexdigest()[:16]
    assert legacy_id != manifest["snapshot_id"]
    legacy_manifest = tmp_path / "mlb" / "snapshots" / legacy_id / "manifest.json"
    legacy_manifest.parent.mkdir(parents=True)
    legacy_bytes = b'{"rejected_legacy_schema":true}\n'
    legacy_manifest.write_bytes(legacy_bytes)

    replay = _run(tmp_path, _client(tmp_path, Network(), offline=True), offline=True)
    assert replay["snapshot_id"] == manifest["snapshot_id"]
    assert legacy_manifest.read_bytes() == legacy_bytes
