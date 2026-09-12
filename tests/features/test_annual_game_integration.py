"""Regression evidence from real postponed games across monthly snapshots."""
import copy
import json
from pathlib import Path

import pyarrow.parquet as pq
import pytest

from baseball_forecast.annual_rollup import MLB_KEYS, _dedup, _merge_mlb_games

ROOT = Path(__file__).resolve().parents[2] / "var/mlb-platform"


@pytest.fixture(scope="module")
def variants():
    groups = {}
    for path in sorted((ROOT / "training/acquisition/mlb").glob("2025-*.record.json")):
        record = json.loads(path.read_text())
        table = ROOT / "mlb/snapshots" / record["snapshot_id"] / "game.parquet"
        if "_empty" in pq.read_schema(table).names:
            continue
        for row in pq.read_table(table).to_pylist():
            groups.setdefault(row["game_id"], []).append(row)
    return {key: rows for key, rows in groups.items() if len(rows) > 1}


def test_actual_schedule_history_is_order_independent_and_preserved(variants):
    assert {key.rsplit(":", 1)[-1] for key in variants} == {"778372", "778431", "777825", "777839", "777459"}
    for game_id, rows in variants.items():
        result = _merge_mlb_games(ROOT, rows)
        assert result == _merge_mlb_games(ROOT, rows[::-1])
        assert result == _merge_mlb_games(ROOT, result + result)
        merged = result[0]
        assert merged["was_postponed"] and merged["is_resumed"]
        assert len([a for a in merged["raw_artifacts"] if a["kind"] == "schedule"]) == 2
        assert set(merged["source_status_evidence"]) == set().union(*(set(r["source_status_evidence"]) for r in rows))
        for key in set(rows[0]) - {"raw_artifacts", "source_status_evidence", "original_scheduled_at", "scheduled_at", "was_postponed", "is_resumed"}:
            assert merged[key] == rows[0][key]
        if game_id.endswith(":778372"):
            assert merged["original_scheduled_at"].startswith("2025-04-11")
            assert merged["scheduled_at"].startswith("2025-07-29")


@pytest.mark.parametrize("field,value", [("official_date", "2099-01-01"), ("away_team_id", "wrong-team"), ("observed_outs", 999)])
def test_real_outcome_or_identity_conflicts_are_not_coalesced(variants, field, value):
    rows = copy.deepcopy(next(iter(variants.values())))
    rows[1][field] = value
    with pytest.raises(ValueError, match="conflicting annual game"):
        _merge_mlb_games(ROOT, rows)


def test_changed_final_revision_and_unproved_schedule_time_reject(variants):
    rows = copy.deepcopy(next(iter(variants.values())))
    next(a for a in rows[1]["raw_artifacts"] if a["kind"] == "live")["payload_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="conflicting annual game"):
        _merge_mlb_games(ROOT, rows)
    rows = copy.deepcopy(next(iter(variants.values())))
    rows[1]["scheduled_at"] = "2099-01-01T00:00:00Z"
    with pytest.raises(ValueError, match="ambiguous annual schedule"):
        _merge_mlb_games(ROOT, rows)


def test_game_local_pa_indices_remain_distinct_and_conflicts_reject():
    first = {"game_id": "game:1", "plate_appearance_id": "0", "hits": 1}
    other = {**first, "game_id": "game:2"}
    assert _dedup([first, other, first], MLB_KEYS["plate_appearance"], "plate_appearance") == [first, other]
    with pytest.raises(ValueError, match="conflicting annual plate_appearance"):
        _dedup([first, {**first, "hits": 0}], MLB_KEYS["plate_appearance"], "plate_appearance")


def test_nonduplicate_game_is_unchanged(variants):
    row = next(iter(variants.values()))[0]
    assert _merge_mlb_games(ROOT, [row]) == [row]
