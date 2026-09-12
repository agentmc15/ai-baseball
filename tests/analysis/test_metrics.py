from __future__ import annotations

from decimal import Decimal
import json
from pathlib import Path
from datetime import datetime, timezone

import pytest

from baseball_core.metrics import (
    LabeledMetric, WobaWeights, aggregate_counts, batting_rates, classify_plate_appearance,
    innings_to_outs, local_woba, outs_to_innings, safe_rate,
)


FIXTURE = Path(__file__).parents[1] / "fixtures" / "baseball" / "synthetic" / "games.json"


def test_frozen_counts_and_integer_outs_match_independent_fixture() -> None:
    frozen = json.loads(FIXTURE.read_text(encoding="utf-8"))
    rows = frozen["canonical_batting_events"]
    counts = aggregate_counts(rows, ("pa", "ab", "h", "hr", "bb", "so", "sf", "tb"))
    assert counts == {"pa": 8, "ab": 5, "h": 3, "hr": 1, "bb": 2, "so": 1, "sf": 1, "tb": 7}
    assert sum(line["outs"] for line in frozen["pitching_lines"]) == 24
    assert innings_to_outs("5.2") == 17
    assert outs_to_innings(17) == "5.2"
    with pytest.raises((TypeError, ValueError)):
        innings_to_outs(5.2)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        innings_to_outs("5.3")


def test_null_denominators_and_missing_obp_inputs_stay_null() -> None:
    assert safe_rate(0, 0) is None
    rates = batting_rates({
        "plate_appearances": 0, "at_bats": 0, "hits": 0, "total_bases": 0,
        "base_on_balls": 0, "strike_outs": 0, "sac_flies": 0,
        "hit_by_pitch": None, "stolen_bases": 0, "caught_stealing": 0,
    })
    assert rates == {"avg": None, "obp": None, "slg": None, "strikeout_rate": None,
                     "walk_rate": None, "stolen_base_success_rate": None}


def test_full_pa_outcomes_and_vintage_safe_named_woba() -> None:
    events = ["single", "double", "triple", "home_run", "walk", "intent_walk",
              "hit_by_pitch", "sac_fly", "catcher_interf", "field_error", "strikeout"]
    lines = [classify_plate_appearance(event) for event in events]
    counts = aggregate_counts(lines, lines[0].keys())
    assert counts["plate_appearances"] == len(events)
    assert counts["hits"] == 4 and counts["at_bats"] == 6
    assert counts["intentional_walks"] == 1 and counts["catcher_interference"] == 1
    published = datetime(2025, 1, 2, tzinfo=timezone.utc)
    weights = WobaWeights(
        "fixture-linear-weights-v1", "independent fixture", 2025, 2025,
        Decimal("0.7"), Decimal("0.72"), Decimal("0.9"), Decimal("1.25"),
        Decimal("1.6"), Decimal("2.0"),
        published, published, datetime(2024, 12, 31, 23, 59, tzinfo=timezone.utc),
    )
    cutoff = datetime(2025, 7, 10, tzinfo=timezone.utc)
    assert local_woba(counts, season=2025, weights=weights, cutoff=cutoff) == pytest.approx(7.17 / 9)
    with pytest.raises(ValueError, match="not available"):
        local_woba(counts, season=2024, weights=weights, cutoff=cutoff)
    assert local_woba({**counts, "hit_by_pitch": None}, season=2025, weights=weights, cutoff=cutoff) is None
    with pytest.raises(ValueError, match="unsupported"):
        classify_plate_appearance("caught_stealing_2b")


def test_nullable_aggregation_validates_observed_values_and_pa_aliases() -> None:
    with pytest.raises(ValueError, match="earned_runs"):
        aggregate_counts([{"earned_runs": None}, {"earned_runs": -1}], ("earned_runs",), nullable_fields=("earned_runs",))
    assert classify_plate_appearance("ground_out")["at_bats"] == 1
    assert classify_plate_appearance("triple_play")["at_bats"] == 1
    assert classify_plate_appearance("batter_interference")["at_bats"] == 1
    with pytest.raises(ValueError, match="corroboration"):
        classify_plate_appearance("other_out")
    assert classify_plate_appearance("other_out", canonical_counts={"plate_appearances": 1, "at_bats": 1})["at_bats"] == 1


def test_woba_weights_are_unavailable_before_publication() -> None:
    weights = WobaWeights(
        "published-v1", "named publication", 2025, 2025,
        *(Decimal(value) for value in (".7", ".72", ".9", "1.25", "1.6", "2")),
        published_at=datetime(2025, 8, 1, tzinfo=timezone.utc),
        available_at=datetime(2025, 8, 2, tzinfo=timezone.utc), fit_through=datetime(2024, 12, 31, 23, 59, tzinfo=timezone.utc),
    )
    with pytest.raises(ValueError, match="not available"):
        local_woba({}, season=2025, weights=weights, cutoff=datetime(2025, 7, 10, tzinfo=timezone.utc))
    naive = WobaWeights(
        "bad-time-v1", "named publication", 2025, 2025,
        *(Decimal(value) for value in (".7", ".72", ".9", "1.25", "1.6", "2")),
        published_at=datetime(2025, 1, 1), available_at=datetime(2025, 1, 1),
        fit_through=datetime(2024, 12, 31),
    )
    with pytest.raises(ValueError, match="timezone-aware"):
        local_woba({}, season=2025, weights=naive, cutoff=datetime(2025, 7, 10, tzinfo=timezone.utc))


def test_provider_and_local_metric_namespaces_cannot_be_blended() -> None:
    assert LabeledMetric("WAR", 2.1, "provider", source="provider-a").source == "provider-a"
    assert LabeledMetric("normalized_offense", 103.0, "local", method_version="local-v1").method_version == "local-v1"
    with pytest.raises(ValueError, match="provider metrics require source"):
        LabeledMetric("WAR", 2.1, "provider")
    with pytest.raises(ValueError, match="local metrics must not claim"):
        LabeledMetric("WAR", 2.1, "local", source="provider-a")
