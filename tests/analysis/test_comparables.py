from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from baseball_core.comparables import HistoricalFeature, find_comparables


UTC = timezone.utc
CUTOFF = datetime(2025, 7, 10, tzinfo=UTC)


def _feature(person: str, name: str, value: float, *, days: int = -1, role: str = "descriptor"):
    when = CUTOFF + timedelta(days=days)
    return HistoricalFeature(person, name, value, when, when, "fixture", role, sample_size=100, coverage=1.0)


def test_comparables_use_only_cutoff_eligible_historical_features() -> None:
    observations = [
        _feature("query", "k_rate", .20), _feature("query", "bb_rate", .10),
        _feature("near", "k_rate", .21), _feature("near", "bb_rate", .11),
        _feature("far", "k_rate", .35), _feature("far", "bb_rate", .03),
        _feature("future", "k_rate", .20, days=1),
        _feature("leak", "bb_rate", .10, role="future_outcome"),
    ]
    result = find_comparables(observations, query_person_id="query", cutoff=CUTOFF,
                              features=("k_rate", "bb_rate"), limit=5, min_common_features=2)
    assert [row.person_id for row in result.comparables] == ["near", "far"]
    assert result.reference_population == ("far", "near")
    assert result.comparables[0].feature_overlap == 1.0
    assert result.comparables[0].feature_sample_sizes == {"k_rate": 100, "bb_rate": 100}
    assert result.comparables[0].minimum_source_coverage == 1.0
    assert result.comparables[0].source_ids == ("fixture",)
    assert result.query_feature_sample_sizes == {"k_rate": 100, "bb_rate": 100}
    assert result.query_minimum_source_coverage == 1.0
    assert result.query_source_ids == ("fixture",)
    assert result.eligible_observations == 6 and result.excluded_observations == 2
    assert result.exclusion_reasons == {"event_after_cutoff": 1, "non_historical_feature_role": 1}
    assert "not a forecast" in result.interpretation


def test_unknown_availability_is_excluded_and_sample_is_reported() -> None:
    unknown = HistoricalFeature("unknown", "x", 1, CUTOFF, None, "fixture", sample_size=10, coverage=1.0)
    result = find_comparables([_feature("query", "x", 1), _feature("peer", "x", 2), unknown],
                              query_person_id="query", cutoff=CUTOFF, features=("x",))
    assert result.reference_population == ("peer",)
    assert result.exclusion_reasons["availability_unknown"] == 1
    with pytest.raises(ValueError, match="no eligible"):
        find_comparables([unknown], query_person_id="unknown", cutoff=CUTOFF, features=("x",))


def test_non_finite_and_uncovered_observations_are_excluded() -> None:
    invalid = [
        HistoricalFeature("nan", "x", float("nan"), CUTOFF, CUTOFF, "fixture", sample_size=1, coverage=1),
        HistoricalFeature("no-sample", "x", 1, CUTOFF, CUTOFF, "fixture", coverage=1),
        HistoricalFeature("no-coverage", "x", 1, CUTOFF, CUTOFF, "fixture", sample_size=1),
    ]
    result = find_comparables([_feature("query", "x", 1), _feature("peer", "x", 2), *invalid], query_person_id="query", cutoff=CUTOFF, features=("x",))
    assert result.reference_population == ("peer",)
    assert result.exclusion_reasons == {"non_finite_value": 1, "sample_unknown": 1, "coverage_unknown": 1}


def test_output_preserves_query_and_comparable_evidence() -> None:
    observations = [
        HistoricalFeature("query", "x", 1, CUTOFF, CUTOFF, "source-a", sample_size=80, coverage=.8),
        HistoricalFeature("peer", "x", 2, CUTOFF, CUTOFF, "source-b", sample_size=40, coverage=.5),
    ]
    result = find_comparables(observations, query_person_id="query", cutoff=CUTOFF, features=("x",))
    assert (result.query_feature_sample_sizes, result.query_minimum_source_coverage, result.query_source_ids) == ({"x": 80}, .8, ("source-a",))
    peer = result.comparables[0]
    assert (peer.feature_overlap, peer.feature_sample_sizes, peer.minimum_source_coverage, peer.source_ids) == (1, {"x": 40}, .5, ("source-b",))
