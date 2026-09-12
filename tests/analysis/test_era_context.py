from datetime import date, datetime, timezone

import pytest

from baseball_core.park import ContactObservation, ParkConfiguration, ParkRegistry, estimate_park_context


UTC = timezone.utc


def obs(identifier: str, venue: str, opponent: str, value: float, year: int, era: str,
        available_year: int | None = None) -> ContactObservation:
    event = datetime(year, 6, 1, tzinfo=UTC)
    available = None if available_year is None else datetime(available_year, 6, 2, tzinfo=UTC)
    return ContactObservation(identifier, event, available, venue, "T", opponent, value,
                              exit_velocity=100, launch_angle=20, spray_angle=0, era_id=era)


def test_fit_cutoff_and_era_freeze_exclude_future_and_unknown_availability() -> None:
    cfg = ParkConfiguration("V", "V-old", "Old", date(2020, 1, 1), date(2025, 12, 31))
    rows = [
        obs("p1", "V", "O", 12, 2024, "pre_abs", 2024),
        obs("p2", "V", "O", 14, 2024, "pre_abs", 2024),
        obs("r1", "R", "O", 10, 2024, "pre_abs", 2024),
        obs("r2", "R", "O", 10, 2024, "pre_abs", 2024),
        obs("future-p", "V", "O", 1000, 2026, "abs", 2026),
        obs("future-r", "R", "O", -1000, 2026, "abs", 2026),
        obs("unknown", "V", "O", 999, 2024, "pre_abs", None),
    ]
    first = estimate_park_context(rows, venue_id="V", configuration=cfg,
                                  fit_cutoff="2025-01-01T00:00:00Z", era_id="pre_abs", prior_samples=0)
    assert first.park_sample == 2
    assert first.reference_sample == 2
    assert first.shrunk_difference == pytest.approx(3)

    changed_future = rows + [obs("more-future", "V", "O", 99999, 2027, "abs", 2027)]
    repeated = estimate_park_context(changed_future, venue_id="V", configuration=cfg,
                                     fit_cutoff="2025-01-01T00:00:00Z", era_id="pre_abs", prior_samples=0)
    assert repeated == first


def test_effective_configuration_overlap_and_wrong_cutoff_are_rejected() -> None:
    old = ParkConfiguration("V", "old", "Old", date(2020, 1, 1), date(2025, 12, 31))
    new = ParkConfiguration("V", "new", "New", date(2026, 1, 1), None)
    registry = ParkRegistry([old, new])
    assert registry.resolve("V", "2025-07-01").configuration_id == "old"
    assert registry.resolve("V", "2026-07-01").configuration_id == "new"
    with pytest.raises(ValueError, match="not yet effective"):
        estimate_park_context([], venue_id="V", configuration=new, fit_cutoff="2025-07-01T00:00:00Z")
    with pytest.raises(ValueError, match="overlapping"):
        ParkRegistry([old, ParkConfiguration("V", "bad", "Bad", date(2025, 1, 1), None)])
