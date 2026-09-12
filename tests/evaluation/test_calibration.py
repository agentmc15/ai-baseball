import pytest

from baseball_forecast.calibration import binary_calibration, interval_calibration, survival_horizon_calibration

POLICY = dict(minimum_clusters=2, tolerance=.1, replicates=100)


def test_probability_bins_reject_global_cancellation_and_keep_sparse_bins():
    actual = [0] * 20 + [1] * 20
    probabilities = [.9] * 20 + [.1] * 20
    result = binary_calibration(actual, probabilities, [str(i) for i in range(40)], minimum_bin_size=5, **POLICY)
    assert sum(actual) / 40 == sum(probabilities) / 40
    assert result["status"] == "regression"
    assert [row["rows"] for row in result["bins"]] == [20, 20]
    sparse = binary_calibration([0, 0, 1], [0, 0, 1], ["a", "b", "c"], minimum_bin_size=2, **POLICY)
    assert sparse["status"] == "insufficient_support"
    assert sum(row["rows"] for row in sparse["bins"]) == 3


def test_interval_evidence_rejects_misses_and_handles_discrete_point_mass():
    clusters = [str(i) for i in range(20)]
    bad = interval_calibration([5.] * 20, [[0., 1., 2.]] * 20, clusters, minimum_support=5, **POLICY)
    assert bad["status"] == "regression"
    assert all(row["observed_coverage"] == 0 and row["mean_width"] > 0 for row in bad["bands"])
    perfect = interval_calibration([0.] * 20, [[0.] * 10] * 20, clusters, minimum_support=5, **POLICY)
    assert perfect["status"] == "pass"
    assert [row["nominal_coverage"] for row in perfect["bands"]] == [.5, .8, .95]
    assert all(row["predicted_interval_mass"] == row["observed_coverage"] == 1 for row in perfect["bands"])
    one_cluster = interval_calibration([0.] * 20, [[0.]] * 20, ["one"] * 20, minimum_support=5, **POLICY)
    assert one_cluster["status"] == "insufficient_support"


def test_ipcw_calibration_retains_early_censors_in_denominator():
    # Each complete cluster has early event, late survivor and early censor.
    # Weights 1.5 recover one unit each of total observed and predicted mass.
    times = [1., 3., 1.] * 12
    events = [True, False, False] * 12
    result = survival_horizon_calibration(times, events, [.5] * 36,
        [str(i // 3) for i in range(36)], horizon=2., event_weights=[1.5] * 36,
        horizon_weights=[1.5] * 36, minimum_bin_size=5, **POLICY)
    assert result["status"] == "pass"
    assert result["rows"] == 36 and result["early_censored_rows"] == 12
    assert result["bins"][0]["observed"] == result["bins"][0]["predicted"] == .5
    assert result["bins"][0]["confidence_interval"] == [0., 0.]
    with pytest.raises(ValueError, match="known finite"):
        survival_horizon_calibration([float("nan")], [False], [.5], ["a"], horizon=2.,
            event_weights=[1.], horizon_weights=[1.], minimum_bin_size=1, **POLICY)


def test_survival_calibration_treats_endpoint_as_surviving():
    result=survival_horizon_calibration([2.]*20,[False]*10+[True]*10,[1.]*20,
        [str(i) for i in range(20)],horizon=2.,event_weights=[1.]*20,horizon_weights=[1.]*20,
        minimum_bin_size=5,**POLICY)
    assert result["status"] == "pass"
    assert result["early_censored_rows"] == 0
    assert result["bins"][0]["observed"] == result["bins"][0]["predicted"] == 1


def test_coverage_and_width_uncertainty_bootstrap_their_own_statistics():
    samples = [[i / 50 for i in range(101)]] * 20 + [[i * 2 for i in range(101)]] * 20
    result = interval_calibration([1.] * 20 + [100.] * 10 + [500.] * 10,
        samples, [str(i) for i in range(40)], minimum_support=5, **POLICY)
    for band in result["bands"]:
        coverage_lo, coverage_hi = band["observed_coverage_interval"]
        width_lo, width_hi = band["mean_width_interval"]
        assert 0 <= coverage_lo < band["observed_coverage"] < coverage_hi <= 1
        assert width_lo < band["mean_width"] < width_hi
        # A coverage interval must not be shifted by its observed-minus-predicted gap.
        residual_lo, residual_hi = band["confidence_interval"]
        assert coverage_lo == pytest.approx(residual_lo + band["predicted_interval_mass"])
        assert coverage_hi == pytest.approx(residual_hi + band["predicted_interval_mass"])
