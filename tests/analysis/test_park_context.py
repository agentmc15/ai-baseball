from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from baseball_core.park import (
    ContactObservation, ForecastWeather, ParkConfiguration, ParkRegistry,
    RoofScenario, RosterMembership, apply_park_context, environmental_scenarios,
    estimate_park_context, estimate_park_fit, legacy_matched_bins, neutralize,
    observed_context_value, roster_on, summarize_contacts, LEGACY_MODE, SHRUNK_MODE,
    LegacyBinEstimate, ShrunkBinEstimate,
)


ROOT = Path(__file__).resolve().parents[2]
UTC = timezone.utc


def dt(day: int) -> datetime:
    return datetime(2025, 6, day, 12, tzinfo=UTC)


def config(venue_id: str = "V1") -> ParkConfiguration:
    return ParkConfiguration(venue_id, f"{venue_id}-2020", "Fixture Park", date(2020, 1, 1), None)


def observation(identifier: str, venue: str, opponent: str, value: float, day: int = 1, **kwargs) -> ContactObservation:
    return ContactObservation(identifier, dt(day), kwargs.pop("available_at", dt(day)), venue,
                              kwargs.pop("team", "T1"), opponent, value, **kwargs)


def context_rows() -> list[ContactObservation]:
    return [
        observation("r1", "V2", "O1", 10, exit_velocity=100, launch_angle=20, spray_angle=0),
        observation("r2", "V3", "O1", 12, exit_velocity=102, launch_angle=22, spray_angle=10),
        observation("r3", "V2", "O2", 20, exit_velocity=98, launch_angle=24, spray_angle=-10),
        observation("r4", "V3", "O2", 22, exit_velocity=104, launch_angle=26, spray_angle=20),
        observation("p1", "V1", "O1", 14, home_team_id="T1", exit_velocity=100, launch_angle=20, spray_angle=0),
        observation("p2", "V1", "O1", 16, home_team_id="T1", exit_velocity=102, launch_angle=22, spray_angle=10),
        observation("p3", "V1", "O2", 24, home_team_id="O2", exit_velocity=98, launch_angle=24, spray_angle=-10),
        observation("p4", "V1", "O2", 26, home_team_id="O2", exit_velocity=104, launch_angle=26, spray_angle=20),
    ]


def test_generic_park_registry_rosters_and_summaries_have_no_team_branch() -> None:
    registry = ParkRegistry.from_json(ROOT / "config/parks.json")
    globe = registry.resolve("5325", "2025-06-01")
    second = ParkRegistry([ParkConfiguration("SECOND", "second-v1", "Second Park", date(2020, 1, 1), None)]).resolve("SECOND", "2025-06-01")
    assert globe.sector(globe.spray_angle(125.42, 150.0)) == "CF"
    assert globe.fence_distance(0) == 407
    assert second.name == "Second Park"

    memberships = [
        RosterMembership("p1", "TEX", date(2025, 1, 1), date(2025, 7, 1)),
        RosterMembership("p2", "TEX", date(2025, 7, 2)),
    ]
    assert roster_on(memberships, "TEX", "2025-07-01") == ("p1",)
    assert roster_on(memberships, "TEX", "2025-07-02") == ("p2",)

    rows = context_rows()
    assert {row.group: row.sample_size for row in summarize_contacts(rows, group_by="home_away")} == {"away": 2, "home": 2}
    assert {row.group for row in summarize_contacts(rows, group_by="direction")} == {"center", "left", "right"}


def test_shrunk_leave_out_opponent_estimate_and_double_apply_guard() -> None:
    estimate = estimate_park_context(context_rows(), venue_id="V1", configuration=config(),
                                     fit_cutoff=dt(10), prior_samples=4)
    assert estimate.raw_difference == pytest.approx(4)
    assert estimate.opponent_corrected_difference == pytest.approx(4)
    assert estimate.shrinkage_weight == pytest.approx(0.5)
    assert estimate.shrunk_difference == pytest.approx(2)
    observed = observed_context_value(20, estimate)
    neutral = neutralize(observed, estimate)
    assert neutral.value == pytest.approx(18)
    assert apply_park_context(neutral, estimate).value == pytest.approx(20)
    with pytest.raises(ValueError, match="double-neutralize"):
        neutralize(neutral, estimate)
    with pytest.raises(TypeError, match="bare numbers"):
        neutralize(20, estimate)
    changed = estimate_park_context(context_rows(), venue_id="V1", configuration=config(),
                                    fit_cutoff=dt(11), prior_samples=4)
    with pytest.raises(ValueError, match="identity/vintage"):
        apply_park_context(neutral, changed)


def test_park_fit_is_generic_and_legacy_unmatched_zero_is_explicit() -> None:
    cfg = config()
    baseline = [observation(f"b{i}", "V1", "O", value, exit_velocity=100, launch_angle=22,
                            spray_angle=0, era_id="base") for i, value in enumerate((300, 302, 304, 306))]
    recent = [observation(f"n{i}", "V1", "O", value, exit_velocity=100, launch_angle=22,
                          spray_angle=0, era_id="new") for i, value in enumerate((290, 294))]
    effects = legacy_matched_bins(baseline + recent, configuration=cfg,
                                  baseline_eras=("base",), recent_eras=("new",))
    player_rows = [
        observation("c1", "V2", "O", 200, exit_velocity=100, launch_angle=22,
                    spray_angle=0, person_id="player-any-team"),
        observation("c2", "V2", "O", 200, exit_velocity=110, launch_angle=35,
                    spray_angle=0, person_id="player-any-team"),
    ]
    legacy = estimate_park_fit(player_rows, configuration=cfg, bin_effects=effects, method=LEGACY_MODE)[0]
    assert legacy.matched_contacts == 1
    assert legacy.coverage == 0.5
    assert legacy.mean_distance_change_ft == pytest.approx(-5.5)
    assert legacy.total_controlled_loss_ft == pytest.approx(11)
    assert legacy.loss_per_100_bbe_ft == pytest.approx(550)
    with pytest.raises(ValueError, match="type/method"):
        estimate_park_fit(player_rows, configuration=cfg, bin_effects=effects, method=SHRUNK_MODE)
    shrunk_effect = ShrunkBinEstimate("CF", 100, 22, 20, -3, dt(1), cfg.configuration_id)
    shrunk = estimate_park_fit(player_rows[:1], configuration=cfg, bin_effects=[shrunk_effect], method=SHRUNK_MODE)[0]
    assert shrunk.mean_distance_change_ft == -3


def test_estimator_rejects_contact_mix_and_era_substitution() -> None:
    rows = context_rows()
    # Huge values with a different shape or era cannot move the matched estimate.
    rows += [observation("shape", "V2", "O1", -999, exit_velocity=114, launch_angle=38,
                         spray_angle=0),
             observation("era", "V2", "O1", -999, exit_velocity=100, launch_angle=20,
                         spray_angle=0, era_id="other")]
    estimate = estimate_park_context(rows, venue_id="V1", configuration=config(),
                                     fit_cutoff=dt(10), prior_samples=0)
    assert estimate.opponent_corrected_difference == pytest.approx(4)


def test_method_validation_rejects_duplicates_and_mislabelling() -> None:
    cfg = config()
    effect = LegacyBinEstimate("CF", 100, 22, 4, 2, -5)
    with pytest.raises(ValueError, match="duplicate"):
        estimate_park_fit([], configuration=cfg, bin_effects=[effect, effect], method=LEGACY_MODE)
    with pytest.raises(ValueError, match="LegacyBinEstimate"):
        LegacyBinEstimate("CF", 100, 22, 4, 2, -5, method=SHRUNK_MODE)


def test_optional_issued_weather_and_roof_scenarios_do_not_gate_analysis() -> None:
    assert environmental_scenarios(cutoff=dt(10))["status"] == "optional_unavailable"
    issued = ForecastWeather("fixture", dt(8), dt(11), 85, 10, 180, proof="archived-run-sha")
    scenarios = environmental_scenarios(
        cutoff=dt(10), weather=issued,
        roof=(RoofScenario("open", 0.25), RoofScenario("closed", 0.75)),
    )
    assert scenarios["weather"] is issued
    assert scenarios["status"] == "optional_available"
    unproved = ForecastWeather("stitched-history", dt(8), dt(11))
    assert environmental_scenarios(cutoff=dt(10), weather=unproved)["weather"] is None
    with pytest.raises(ValueError, match="sum to one"):
        environmental_scenarios(cutoff=dt(10), roof=(RoofScenario("open", 0.2),))
