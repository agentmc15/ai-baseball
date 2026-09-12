import math

import pytest

from baseball_forecast.scores import (
    brier_score, empirical_crps, interval_coverage, ipcw_brier_score, log_loss,
    mean_absolute_error, weighted_absolute_error, TrainingCensoringEstimate,
    TrainingFollowUp, fit_training_censoring,
)
from datetime import datetime, timezone


def test_independent_toy_score_oracles():
    assert mean_absolute_error([0, 2], [1, 4]) == 1.5
    assert brier_score([0, 1], [0.25, 0.75]) == 0.0625
    assert log_loss([0, 1], [0.25, 0.75]) == pytest.approx(-math.log(0.75))
    assert empirical_crps([1], [[0, 2]]) == 0.5  # 1 - .5 * (4/4)
    assert weighted_absolute_error([0, 1], [1, 0], [1, 3]) == 1
    assert interval_coverage([1, 5], [0, 4], [2, 4]) == (0.5, 1.0)


def test_probability_boundaries_and_survival_support():
    assert log_loss([1], [1]) == 0
    assert math.isinf(log_loss([1], [0]))
    with pytest.raises(ValueError):
        brier_score([1], [1.1])
    censoring = TrainingCensoringEstimate(time_points=(1,5),survival_probabilities=(.5,.5), training_population_sha256="a"*64,
        fold_id="f", horizon=3, time_unit="months", fit_cutoff=datetime(2020,1,1,tzinfo=timezone.utc), maximum_follow_up=5)
    assert ipcw_brier_score([1, 5], [True, False], [0.4, 0.8], horizon=3,
                            censoring=censoring) == pytest.approx(0.12)
    with pytest.raises(ValueError, match="training censoring support"):
        ipcw_brier_score([5], [False], [0.8], horizon=6,
                         censoring=censoring.model_copy(update={"time_points":(5,),"survival_probabilities": (.5,), "horizon": 6}))
    with pytest.raises(ValueError):
        ipcw_brier_score([float("nan")], [False], [.8], horizon=3,
                         censoring=censoring.model_copy(update={"time_points":(5,),"survival_probabilities": (.5,)}))
    with pytest.raises(ValueError):
        ipcw_brier_score([1], [True], [.8], horizon=-1,
                         censoring=censoring.model_copy(update={"time_points":(5,),"survival_probabilities": (.5,)}))


def test_censor_curve_is_fit_from_training_rows_and_bound_horizon():
    cutoff=datetime(2020,1,1,tzinfo=timezone.utc)
    curve=fit_training_censoring([
        TrainingFollowUp(row_id="a",origin=datetime(2019,1,1,tzinfo=timezone.utc),observed_end=datetime(2019,2,1,tzinfo=timezone.utc),event_observed=False),
        TrainingFollowUp(row_id="b",origin=datetime(2019,1,1,tzinfo=timezone.utc),observed_end=datetime(2019,4,1,tzinfo=timezone.utc),event_observed=True),
        TrainingFollowUp(row_id="c",origin=datetime(2019,1,1,tzinfo=timezone.utc),observed_end=datetime(2019,6,1,tzinfo=timezone.utc),event_observed=True),
    ],fold_id="f",horizon=3,time_unit="months",fit_cutoff=cutoff)
    assert curve.survival_probabilities == pytest.approx((2/3,2/3,2/3), abs=1e-12)
    with pytest.raises(ValueError,match="precedes"):
        fit_training_censoring([TrainingFollowUp(row_id="a",origin=cutoff,observed_end=datetime(2019,1,1,tzinfo=timezone.utc),event_observed=False)],
            fold_id="f",horizon=1,time_unit="months",fit_cutoff=cutoff)
    with pytest.raises(ValueError,match="differs"):
        ipcw_brier_score([3],[True],[.5],horizon=2,censoring=curve)


def test_survival_horizon_is_half_open_and_zero_tail_is_allowed():
    cutoff=datetime(2021,6,1,tzinfo=timezone.utc)
    rows=[TrainingFollowUp(row_id=str(i),origin=datetime(2020,1,1,tzinfo=timezone.utc),
        observed_end=datetime(2021,2,4,tzinfo=timezone.utc),event_observed=False) for i in range(4)]
    curve=fit_training_censoring(rows,fold_id="f",horizon=365,time_unit="days",fit_cutoff=cutoff)
    assert curve.survival_probabilities[-1] == 0
    assert curve.probability_before(365) == 1
    # A known non-event or an event exactly at tau is a survivor at tau.
    assert ipcw_brier_score([365,365],[False,True],[0,.9],horizon=365,censoring=curve) == pytest.approx(.505)
    # Only a censor strictly before tau is omitted; an event strictly before tau is scored.
    assert ipcw_brier_score([364,364],[False,True],[.9,.9],horizon=365,censoring=curve) == pytest.approx(.405)
