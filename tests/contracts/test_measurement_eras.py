from __future__ import annotations

from datetime import date

import pytest

from baseball_core.tracking import measurement_era_for, validate_measurement_era


def test_2026_changes_plate_and_zone_definitions() -> None:
    old = measurement_era_for(date(2025, 12, 31))
    new = measurement_era_for(date(2026, 1, 1))
    assert old.plate_location_reference == "front_of_home_plate"
    assert old.strike_zone_bounds == "operator_set"
    assert new.plate_location_reference == "middle_of_home_plate"
    assert new.strike_zone_bounds == "abs_definition"


def test_incompatible_coordinate_era_is_rejected() -> None:
    with pytest.raises(ValueError, match="incompatible coordinate era"):
        validate_measurement_era(date(2026, 6, 1), "statcast-through-2025")
