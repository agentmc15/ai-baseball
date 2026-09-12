from datetime import datetime, timezone

import pytest

from baseball_core.contracts import AvailabilityProvenance
from baseball_forecast.evaluation import PopulationRegime, TemporalFold, VintageClass
from baseball_forecast.splits import EvaluationRow, assert_identical_population, validate_fold_rows

UTC = timezone.utc
dt = lambda y, m=1, d=1: datetime(y, m, d, tzinfo=UTC)


def fold():
    return TemporalFold(fold_id="f", train_start=dt(2020), train_end=dt(2022,12,31),
                        validation_start=dt(2024), validation_end=dt(2024,12,31),
                        fit_cutoff=dt(2023,12,31), final_holdout=True, tuning_permitted=False)


def row(row_id, person, org, start, end, feature, available=None,
        provenance=AvailabilityProvenance.RETROSPECTIVE):
    return EvaluationRow(row_id=row_id, person_id=person, organization_id=org,
                         feature_cutoff=feature, target_start=start, target_end=end,
                         follow_up_complete_through=end, available_at=available,
                         availability_provenance=provenance)


def test_mature_purged_player_disjoint_rows_and_population_fingerprint():
    train = row("t", "p1", "o1", dt(2022), dt(2022,12,31), dt(2021,12,31))
    test = row("e", "p2", "o2", dt(2024), dt(2024,12,31), dt(2023,12,31))
    assert validate_fold_rows([train], [test], fold=fold(), vintage=VintageClass.RETROSPECTIVE,
                              regime=PopulationRegime.PLAYER_DISJOINT)[1] == (test,)
    assert len(assert_identical_population(["e"], ["e"])) == 64
    with pytest.raises(ValueError, match="populations/order"):
        assert_identical_population(["a"], ["b"])


def test_future_overlap_immaturity_and_fabricated_issuance_reject():
    good = row("e", "p2", "o2", dt(2024), dt(2024,12,31), dt(2023,12,31), dt(2023,12,30),
               AvailabilityProvenance.EXACT_SOURCE_TIME)
    overlapping = row("t", "p1", "o1", dt(2023), dt(2024,2), dt(2022))
    with pytest.raises(ValueError, match="window|overlaps"):
        validate_fold_rows([overlapping], [good], fold=fold(), vintage=VintageClass.STRICT_AS_ISSUED,
                           regime=PopulationRegime.RETURNING_PLAYER)
    bad_issue = good.model_copy(update={"available_at": None, "availability_provenance": AvailabilityProvenance.UNKNOWN})
    train = row("t", "p1", "o1", dt(2022), dt(2022,12,31), dt(2021), dt(2020,12,31),
                AvailabilityProvenance.EXACT_SOURCE_TIME)
    with pytest.raises(ValueError, match="exact source"):
        validate_fold_rows([train], [bad_issue], fold=fold(), vintage=VintageClass.STRICT_AS_ISSUED,
                           regime=PopulationRegime.RETURNING_PLAYER)


def test_training_rows_outside_fold_and_intrinsic_reverse_chronology_reject():
    evaluation = row("e", "p2", "o2", dt(2024), dt(2024,12,31), dt(2023,12,31))
    before = row("t", "p1", "o1", dt(2019), dt(2019,12,31), dt(2018))
    with pytest.raises(ValueError, match="training window"):
        validate_fold_rows([before], [evaluation], fold=fold(), vintage=VintageClass.RETROSPECTIVE,
                           regime=PopulationRegime.RETURNING_PLAYER)
    reversed_row = row("r", "p1", "o1", dt(2022), dt(2022,12,31), dt(2022,6))
    with pytest.raises(ValueError, match="feature_cutoff"):
        validate_fold_rows([reversed_row], [evaluation], fold=fold(), vintage=VintageClass.RETROSPECTIVE,
                           regime=PopulationRegime.RETURNING_PLAYER)
