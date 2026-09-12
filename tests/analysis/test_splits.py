from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

import pyarrow as pa
import pyarrow.parquet as pq

from baseball_core.analysis import (
    SplitSpec, summarize_batting, summarize_pitching, summarize_running,
    unavailable_summary,
)
from baseball_core.metrics import WobaWeights
from mlb_engine.analysis import MlbAnalysisService


def _batting(game: str, side: str, date_value: str, pa: int, ab: int, hits: int, walks: int):
    return {
        "game_id": game, "season": 2025, "official_date": date_value,
        "home_away": side, "level_id": "MLB", "opponent_id": "opp-a",
        "plate_appearances": pa, "at_bats": ab, "runs": 0, "hits": hits,
        "doubles": 0, "triples": 0, "home_runs": 0, "rbi": 0,
        "base_on_balls": walks, "strike_outs": 1, "stolen_bases": 0,
        "caught_stealing": 0, "sac_flies": 0, "sac_bunts": 0,
        "total_bases": hits, "hit_by_pitch": None, "intentional_walks": None,
        "catcher_interference": None,
    }


def test_split_counts_recover_whole_and_rates_are_not_averaged() -> None:
    rows = [_batting("g1", "home", "2025-04-01", 1, 1, 1, 0),
            _batting("g2", "away", "2025-04-02", 9, 9, 0, 0)]
    whole = summarize_batting(rows)
    home = summarize_batting(rows, SplitSpec(home_away="home"))
    away = summarize_batting(rows, SplitSpec(home_away="away"))
    assert home.counts["hits"] + away.counts["hits"] == whole.counts["hits"] == 1
    assert home.counts["at_bats"] + away.counts["at_bats"] == whole.counts["at_bats"] == 10
    assert whole.rates["avg"] == 0.1
    assert (home.rates["avg"] + away.rates["avg"]) / 2 != whole.rates["avg"]


def test_running_rate_preserves_zero_exposure_and_missing_counts() -> None:
    cases = [
        (0, 2, 0.0, "observed", {}),
        (0, 0, None, "observed", {"stolen_base_success_rate": "zero stolen-base attempts"}),
        (3, 1, 0.75, "observed", {}),
    ]
    for stolen_bases, caught_stealing, expected, status, unavailable in cases:
        row = {
            **_batting("g1", "home", "2025-04-01", 1, 1, 0, 0),
            "stolen_bases": stolen_bases,
            "caught_stealing": caught_stealing,
        }
        summary = summarize_running([row])
        assert summary.rates["stolen_base_success_rate"] == expected
        assert summary.coverage.status == status
        assert summary.unavailable_families == unavailable

    for missing in ("stolen_bases", "caught_stealing"):
        row = {
            **_batting("g1", "home", "2025-04-01", 1, 1, 0, 0),
            "stolen_bases": 0,
            "caught_stealing": 2,
            missing: None,
        }
        summary = summarize_running([row])
        assert summary.rates["stolen_base_success_rate"] is None
        assert summary.coverage.status == "partial" and summary.coverage.observed == 0
        assert missing in summary.unavailable_families["stolen_base_success_rate"]


def test_running_partial_rows_do_not_coerce_missing_counts_to_zero() -> None:
    complete = {
        **_batting("g1", "home", "2025-04-01", 1, 1, 0, 0),
        "stolen_bases": 3,
        "caught_stealing": 1,
    }
    partial = {
        **_batting("g2", "away", "2025-04-02", 1, 1, 0, 0),
        "stolen_bases": None,
        "caught_stealing": 2,
    }
    summary = summarize_running([complete, partial])
    assert summary.counts == {"stolen_bases": None, "caught_stealing": 3}
    assert summary.rates["stolen_base_success_rate"] is None
    assert summary.coverage.status == "partial"
    assert summary.coverage.eligible == 2 and summary.coverage.observed == 1
    assert "1 of 2 selected rows complete" in summary.coverage.reason


def test_career_season_date_level_opponent_and_missing_context_splits() -> None:
    rows = [{**_batting("g1", "home", "2025-04-01", 4, 3, 1, 1), "bat_side": "L", "pitch_hand": "R"},
            {**_batting("g2", "away", "2024-07-01", 4, 4, 2, 0), "season": 2024, "level_id": "AAA", "opponent_id": "opp-b"}]
    selected = summarize_batting(rows, SplitSpec(
        seasons=(2025,), start_date=date(2025, 4, 1), end_date=date(2025, 4, 30),
        levels=("MLB",), opponent_ids=("opp-a",),
    ))
    assert selected.coverage.observed == 1 and selected.counts["plate_appearances"] == 4
    missing_position = summarize_batting(rows, SplitSpec(positions=("C",)))
    assert missing_position.coverage.status == "unavailable"
    assert "position" in missing_position.coverage.reason
    handed = summarize_batting(rows, SplitSpec(batter_hand="L", pitcher_hand="R"))
    assert handed.coverage.observed == 1 and handed.counts["hits"] == 1


def test_pitching_uses_outs_for_arithmetic_and_role_context_is_honest() -> None:
    rows = [{"season": 2025, "official_date": "2025-04-01", "role": "starter",
             "outs": 17, "batters_faced": 22, "hits": 5, "runs": 2, "earned_runs": 2,
             "base_on_balls": 1, "strike_outs": 6, "home_runs": 1}]
    summary = summarize_pitching(rows, SplitSpec(roles=("starter",)))
    assert summary.counts["outs"] == 17 and summary.rates["innings_display"] == "5.2"
    assert summary.rates["era"] == 54 / 17
    unavailable = unavailable_summary("fielding", "opportunities not covered")
    assert unavailable.coverage.status == "structurally_unavailable"
    assert unavailable.counts == {} and unavailable.rates == {}
    missing_er = summarize_pitching([{**rows[0], "earned_runs": None}])
    assert missing_er.counts["outs"] == 17 and missing_er.rates["era"] is None


def test_snapshot_service_joins_opponent_and_uses_pa_handedness(tmp_path) -> None:
    pq.write_table(pa.Table.from_pylist([{
        "game_id": "g1", "season": "2025", "official_date": "2025-04-01",
        "home_team_id": "home", "away_team_id": "away",
    }]), tmp_path / "game.parquet")
    pq.write_table(pa.Table.from_pylist([{
        **_batting("g1", "ignored", "ignored", 2, 1, 1, 1),
        "person_id": "hitter", "team_id": "away",
    }]), tmp_path / "player_game_batting.parquet")
    pq.write_table(pa.Table.from_pylist([
        {"game_id": "g1", "plate_appearance_id": "0", "person_id": "hitter",
         "event_at": "2025-04-02T00:05:00Z", "half_inning": "top", "result_event_type": "single",
         "is_complete": True, "bat_side": "L", "pitch_hand": "R"},
        {"game_id": "g1", "plate_appearance_id": "1", "person_id": "hitter",
         "event_at": "2025-04-01T18:05:00Z", "half_inning": "top", "result_event_type": "walk",
         "is_complete": True, "bat_side": "L", "pitch_hand": "R"},
    ]), tmp_path / "plate_appearance.parquet")
    service = MlbAnalysisService([tmp_path])
    road = service.batting("hitter", SplitSpec(home_away="away", opponent_ids=("home",)))
    assert road.counts["plate_appearances"] == 2
    publication = datetime(2025, 1, 1, tzinfo=timezone.utc)
    weights = WobaWeights("fixture-v1", "fixture", 2025, 2025, *(Decimal(value) for value in ("0.7", "0.72", "0.9", "1.25", "1.6", "2.0")), publication, publication, datetime(2024, 12, 31, 23, 59, tzinfo=timezone.utc))
    handed = service.batting("hitter", SplitSpec(seasons=(2025,), start_date=date(2025, 4, 1), end_date=date(2025, 4, 1), batter_hand="L", pitcher_hand="R"), woba_weights=weights, cutoff=datetime(2025, 7, 10, tzinfo=timezone.utc))
    assert handed.counts["plate_appearances"] == 2
    assert handed.local_metrics[0].namespace == "local" and handed.local_metrics[0].value == 0.8
    assert service.fielding("hitter").coverage.status == "structurally_unavailable"
    assert handed.counts["runs"] is None and handed.counts["rbi"] is None


def test_overlapping_snapshots_deduplicate_and_conflicts_fail(tmp_path) -> None:
    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir(); second.mkdir()
    game = {"game_id": "g1", "season": "2025", "official_date": "2025-04-01", "home_team_id": "home", "away_team_id": "away"}
    batting = {**_batting("g1", "ignored", "ignored", 8, 7, 2, 1), "person_id": "hitter", "team_id": "away"}
    for directory in (first, second):
        pq.write_table(pa.Table.from_pylist([game]), directory / "game.parquet")
        pq.write_table(pa.Table.from_pylist([batting]), directory / "player_game_batting.parquet")
    assert MlbAnalysisService([first, second]).batting("hitter").counts["plate_appearances"] == 8
    pq.write_table(pa.Table.from_pylist([{**batting, "hits": 3}]), second / "player_game_batting.parquet")
    import pytest
    with pytest.raises(ValueError, match="conflicting canonical"):
        MlbAnalysisService([first, second]).batting("hitter")


def test_absent_pa_lane_and_partial_context_are_not_measured_zero(tmp_path) -> None:
    service = MlbAnalysisService([tmp_path])
    unavailable = service.batting("hitter", SplitSpec(batter_hand="L"))
    assert unavailable.coverage.status == "structurally_unavailable" and unavailable.counts == {}
    assert service.pitching("pitcher").coverage.status == "structurally_unavailable"
    rows = [_batting("g1", "home", "2025-04-01", 1, 1, 1, 0), {**_batting("g2", "away", "2025-04-02", 1, 1, 0, 0), "home_away": None}]
    partial = summarize_batting(rows, SplitSpec(home_away="home"))
    assert partial.coverage.status == "partial" and partial.coverage.eligible == 2 and partial.coverage.observed == 1
