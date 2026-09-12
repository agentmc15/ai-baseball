from baseball_forecast.evaluation import EvaluationDecision, MetricRule
from baseball_forecast.promotion import clustered_mean_difference_interval, clustered_metric_difference_interval, decide_promotion

RULE = MetricRule(name="brier", practical_margin=0.01, confidence_level=0.95)


def test_cluster_resampling_is_deterministic_and_preserves_cluster_blocks():
    one = clustered_mean_difference_interval([1,1,2,2], [0,0,1,1], ["a","a","b","b"], seed=9)
    two = clustered_mean_difference_interval([1,1,2,2], [0,0,1,1], ["a","a","b","b"], seed=9)
    assert one == two == (1.0, 1.0, 1.0)
    point, _, _ = clustered_metric_difference_interval([0,0], [1,-1], [0,0], ["a","b"],
                                                        metric="absolute_bias", replicates=100)
    assert point == 0  # recomputed abs(mean error), not mean absolute error


def test_preregistered_winner_tie_loss_and_insufficient_support():
    common = dict(minimum_support=100, rule=RULE, calibration_ok=True, subgroup_regression=False)
    assert decide_promotion(support=99, improvement=1, confidence_low=1, confidence_high=1, **common) is EvaluationDecision.INSUFFICIENT_SUPPORT
    assert decide_promotion(support=100, improvement=.03, confidence_low=.02, confidence_high=.04, **common) is EvaluationDecision.WINNER
    assert decide_promotion(support=100, improvement=0, confidence_low=-.01, confidence_high=.01, **common) is EvaluationDecision.TIE
    assert decide_promotion(support=100, improvement=-.03, confidence_low=-.04, confidence_high=-.02, **common) is EvaluationDecision.LOSS
    assert decide_promotion(support=100, improvement=.03, confidence_low=.02, confidence_high=.04,
                            minimum_support=100, rule=RULE, calibration_ok=False,
                            subgroup_regression=False) is EvaluationDecision.LOSS
    import pytest
    with pytest.raises(ValueError, match="inside"):
        decide_promotion(support=100, improvement=-999, confidence_low=.02, confidence_high=.04, **common)
    with pytest.raises(ValueError, match="reversed"):
        decide_promotion(support=100, improvement=1.5, confidence_low=2, confidence_high=1, **common)
