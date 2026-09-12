import hashlib
import json
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

import pandas as pd

from baseball_core.park import (
    ContactObservation, LEGACY_MODE, LegacyBinEstimate, ParkConfiguration,
    VisitorEvent, legacy_matched_bins, summarize_home_club_visitors,
    summarize_legacy_bins,
)
from scripts.analyze_globe_life_sector_suppression import sector_from_angle
from scripts.compare_globe_life_visitors import summarize_globe_life


ROOT = Path(__file__).resolve().parents[2]
UTC = timezone.utc


def test_rangers_legacy_raw_mode_reproduces_frozen_fixture() -> None:
    fixture = json.loads((ROOT / "tests/fixtures/baseball/synthetic/park_context.json").read_text())
    expected = fixture["legacy_expected"]
    cfg = ParkConfiguration("5325", "globe-life-2020-v1", "Globe Life Field", date(2020, 1, 1), None)
    rows = []
    for index, value in enumerate((300, 302, 304, 306)):
        rows.append(ContactObservation(f"b{index}", datetime(2023, 6, index + 1, tzinfo=UTC),
                                       datetime(2023, 6, index + 2, tzinfo=UTC), "5325", "TEX", "O", value,
                                       100, 22, 0, era_id="baseline_2022_23"))
    for index, value in enumerate((290, 294)):
        rows.append(ContactObservation(f"r{index}", datetime(2026, 6, index + 1, tzinfo=UTC),
                                       datetime(2026, 6, index + 2, tzinfo=UTC), "5325", "TEX", "O", value,
                                       100, 22, 0, era_id="recent_2025_26"))
    result = legacy_matched_bins(rows, configuration=cfg, baseline_eras=("baseline_2022_23",),
                                 recent_eras=("recent_2025_26",))
    assert LEGACY_MODE == expected["mode"]
    assert len(result) == 1
    assert result[0].method == LEGACY_MODE
    assert result[0].sector == expected["sector"]
    assert result[0].ev_bin == expected["ev_bin"]
    assert result[0].la_bin == expected["la_bin"]
    assert result[0].baseline_n == expected["baseline_n"]
    assert result[0].recent_n == expected["recent_n"]
    assert result[0].distance_change == pytest.approx(expected["distance_change_ft"], abs=expected["absolute_tolerance"])


def test_stored_july_cutoff_is_exclusive_and_legacy_research_files_are_unchanged() -> None:
    fixture = json.loads((ROOT / "tests/fixtures/baseball/synthetic/park_context.json").read_text())
    cutoff = fixture["legacy_statcast_cutoff"]
    assert cutoff["semantics"] == "exclusive game_date_lt"
    assert cutoff["latest_observed_game_date"] == "2026-07-08"

    inventory = json.loads((ROOT / "docs/legacy_inventory.json").read_text())
    recorded = inventory["manifest_cutoffs"]["data/processed/manifest.json"]
    assert recorded["statcast_exclusive_game_date_lt"] == cutoff["value"]
    assert "game_date_lt=2026-07-10" in recorded["created_at_local_note"]
    pinned = {row["path"]: row["sha256"] for row in inventory["files"]}
    paths = [
        "scripts/analyze_globe_life_sector_suppression.py",
        "scripts/compare_globe_life_visitors.py",
        "data/processed/globe_life_sector_matched_summary_2025_26_vs_2022_23.csv",
        "reports/globe_life_sector_suppression.md",
    ]
    for relative in paths:
        assert hashlib.sha256((ROOT / relative).read_bytes()).hexdigest() == pinned[relative]


def test_legacy_boundaries_and_weighted_sector_summary_match_preserved_oracles() -> None:
    cfg = ParkConfiguration("5325", "globe-life-2020-v1", "Globe Life Field", date(2020, 1, 1), None)
    for angle in (-27, -9, 9, 27):
        assert cfg.legacy_sector(angle) == sector_from_angle(angle)

    bins = pd.read_csv(ROOT / "data/processed/globe_life_sector_matched_bins_2025_26_vs_2022_23.csv")
    effects = [LegacyBinEstimate(str(row.sector), int(row.ev_bin), int(row.la_bin),
                                 int(row.n_baseline_2022_23), int(row.n_recent_2025_26),
                                 float(row.distance_change_ft)) for row in bins.itertuples()]
    actual = {row.sector: row for row in summarize_legacy_bins(effects)}
    oracle = pd.read_csv(ROOT / "data/processed/globe_life_sector_matched_summary_2025_26_vs_2022_23.csv")
    for row in oracle.itertuples():
        assert actual[row.sector].matched_recent_bbe == row.matched_recent_bbe
        assert actual[row.sector].weighted_distance_change_ft == pytest.approx(row.weighted_distance_change_ft)


def test_generic_visitor_summary_matches_preserved_source_function() -> None:
    source = pd.DataFrame([
        {"game_year": 2025, "home_team": "AAA", "away_team": "BBB", "inning_topbot": "Bot",
         "woba_value": .7, "woba_denom": 1, "estimated_woba_using_speedangle": .6,
         "estimated_slg_using_speedangle": 1.1, "launch_speed": 100, "launch_angle": 20,
         "launch_speed_angle": 6, "hit_distance_sc": 390, "events": "home_run", "bb_type": "fly_ball",
         "bat_speed": None, "swing_length": None},
        {"game_year": 2025, "home_team": "AAA", "away_team": "BBB", "inning_topbot": "Top",
         "woba_value": 0, "woba_denom": 1, "estimated_woba_using_speedangle": None,
         "estimated_slg_using_speedangle": .2, "launch_speed": 90, "launch_angle": 10,
         "launch_speed_angle": 2, "hit_distance_sc": 180, "events": "strikeout", "bb_type": "line_drive",
         "bat_speed": None, "swing_length": None},
    ])
    oracle = summarize_globe_life(source.rename(columns={"home_team": "_home"}).assign(home_team=lambda x: x["_home"])
                                  .assign(home_team="TEX"))
    # Relabeling the club is the only difference; calculations remain generic.
    events = [VisitorEvent(2025, "AAA", "AAA", .7, 1, .6, 1.1, "home_run", "fly_ball", 100, 20, 6),
              VisitorEvent(2025, "BBB", "AAA", 0, 1, None, .2, "strikeout", "line_drive", 90, 10, 2)]
    shared = {row.group: row for row in summarize_home_club_visitors(events, home_club_id="AAA")}
    source_rows = {row.group: row for row in oracle.itertuples()}
    assert shared["home_club"].woba == pytest.approx(source_rows["Rangers"].woba)
    assert shared["visitors"].xwoba_approx == pytest.approx(source_rows["Visitors"].xwoba_approx)
    assert shared["visitors"].source_counts["estimated_woba_bbe"] == 0

    missing = summarize_home_club_visitors(
        [VisitorEvent(2025, "AAA", "AAA", None, 1, None, None, bb_type="fly_ball",
                      exit_velocity=100, launch_angle=20)], home_club_id="AAA")[0]
    assert missing.woba is None
    assert missing.xwoba_approx is None
    assert missing.barrel_rate_bbe is None
    with pytest.raises(ValueError, match="outside"):
        summarize_home_club_visitors([VisitorEvent(2025, "BBB", "CCC")], home_club_id="AAA")


def test_visitor_event_rates_require_complete_pa_event_and_denominator_coverage() -> None:
    missing_event = VisitorEvent(2025, "AAA", "AAA", woba_value=.3, woba_denom=1, event=None)
    summary = summarize_home_club_visitors([missing_event], home_club_id="AAA")[0]
    assert (summary.hr, summary.strikeouts, summary.walks) == (None, None, None)
    assert (summary.hr_per_pa, summary.strikeout_rate, summary.walk_rate) == (None, None, None)
    assert summary.source_counts["pa_event_numerator"] == 0
    assert summary.source_counts["pa_event_denominator"] == 1

    missing_denom = VisitorEvent(2025, "AAA", "AAA", event="home_run")
    partial = summarize_home_club_visitors(
        [VisitorEvent(2025, "AAA", "AAA", 0, 1, event="strikeout"), missing_denom],
        home_club_id="AAA",
    )[0]
    assert partial.hr is None and partial.strikeout_rate is None
    assert partial.source_counts["terminal_events_missing_denom"] == 1

    legacy = summarize_home_club_visitors(
        [missing_event], home_club_id="AAA", legacy_missing_as_zero=True,
    )[0]
    assert (legacy.hr, legacy.strikeouts, legacy.walks) == (0, 0, 0)
    assert legacy.hr_per_pa == 0
