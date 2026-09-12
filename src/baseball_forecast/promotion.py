"""Frozen baseline/challenger promotion decisions and clustered uncertainty."""

from __future__ import annotations

import math
import random
from collections import defaultdict
from collections.abc import Sequence

from .evaluation import EvaluationDecision, MetricRule
from .scores import brier_score, log_loss


def clustered_mean_difference_interval(
    baseline_losses: Sequence[float], challenger_losses: Sequence[float], clusters: Sequence[str],
    *, replicates: int = 2000, confidence_level: float = 0.95, seed: int = 17,
) -> tuple[float, float, float]:
    if not baseline_losses or len(baseline_losses) != len(challenger_losses) or len(clusters) != len(baseline_losses):
        raise ValueError("paired losses and clusters must be nonempty and aligned")
    if replicates < 100 or not 0.5 < confidence_level < 1:
        raise ValueError("invalid bootstrap configuration")
    grouped: dict[str, list[float]] = defaultdict(list)
    for base, challenge, cluster in zip(baseline_losses, challenger_losses, clusters, strict=True):
        if not math.isfinite(base) or not math.isfinite(challenge) or not cluster:
            raise ValueError("finite paired losses and nonempty clusters are required")
        grouped[cluster].append(base - challenge)  # positive means challenger improves
    keys = sorted(grouped)
    rng = random.Random(seed)
    draws = []
    for _ in range(replicates):
        sampled = [rng.choice(keys) for _ in keys]
        values = [value for key in sampled for value in grouped[key]]
        draws.append(math.fsum(values) / len(values))
    draws.sort()
    alpha = (1 - confidence_level) / 2
    lo = draws[max(0, math.floor(alpha * replicates))]
    hi = draws[min(replicates - 1, math.ceil((1 - alpha) * replicates) - 1)]
    point = math.fsum(b - c for b, c in zip(baseline_losses, challenger_losses, strict=True)) / len(baseline_losses)
    return point, lo, hi


def clustered_metric_difference_interval(
    actual: Sequence[float], baseline: Sequence[float], challenger: Sequence[float], clusters: Sequence[str],
    *, metric: str, weights: Sequence[float] | None = None, replicates: int = 2000,
    confidence_level: float = .95, seed: int = 17,
) -> tuple[float, float, float]:
    """Cluster bootstrap that recomputes nonadditive metrics on each sampled block."""
    n = len(actual)
    if not n or len(baseline) != n or len(challenger) != n or len(clusters) != n:
        raise ValueError("metric inputs and clusters must be nonempty and aligned")
    weights = tuple(1.0 for _ in actual) if weights is None else tuple(weights)
    if len(weights) != n or any(not math.isfinite(x) for seq in (actual, baseline, challenger, weights) for x in seq):
        raise ValueError("metric inputs must be finite and aligned")
    if any(w < 0 for w in weights):
        raise ValueError("weights must be nonnegative")
    grouped: dict[str, list[int]] = defaultdict(list)
    for index, cluster in enumerate(clusters):
        if not cluster:
            raise ValueError("cluster IDs must be nonempty")
        grouped[cluster].append(index)
    keys = sorted(grouped)
    def score(prediction: Sequence[float], indexes: Sequence[int]) -> float:
        errors = [prediction[i] - actual[i] for i in indexes]
        if metric == "absolute_bias":
            return abs(math.fsum(errors) / len(errors))
        if metric == "exposure_weighted_mae":
            denominator = math.fsum(weights[i] for i in indexes)
            if denominator <= 0:
                raise ValueError("sampled exposure denominator must be positive")
            return math.fsum(weights[i] * abs(errors[j]) for j, i in enumerate(indexes)) / denominator
        raise ValueError("unsupported clustered metric")
    all_indexes = list(range(n))
    point = score(baseline, all_indexes) - score(challenger, all_indexes)
    rng, draws = random.Random(seed), []
    for _ in range(replicates):
        indexes = [i for _ in keys for i in grouped[rng.choice(keys)]]
        draws.append(score(baseline, indexes) - score(challenger, indexes))
    draws.sort(); alpha = (1-confidence_level)/2
    return point, draws[math.floor(alpha*replicates)], draws[min(replicates-1, math.ceil((1-alpha)*replicates)-1)]


def decide_promotion(*, support: int, minimum_support: int, rule: MetricRule,
                     improvement: float, confidence_low: float, confidence_high: float,
                     calibration_ok: bool, subgroup_regression: bool) -> EvaluationDecision:
    if isinstance(support, bool) or isinstance(minimum_support, bool) or support < 0 or minimum_support < 1:
        raise ValueError("support values must be nonnegative integers")
    if not isinstance(support, int) or not isinstance(minimum_support, int):
        raise ValueError("support values must be integers")
    values = (improvement, confidence_low, confidence_high)
    if not all(math.isfinite(value) for value in values):
        raise ValueError("promotion evidence must be finite")
    if confidence_low > confidence_high:
        raise ValueError("confidence interval is reversed")
    if not confidence_low <= improvement <= confidence_high:
        raise ValueError("point improvement must lie inside its confidence interval")
    if support < minimum_support:
        return EvaluationDecision.INSUFFICIENT_SUPPORT
    if not calibration_ok or subgroup_regression:
        return EvaluationDecision.LOSS
    # Improvement is normalized so positive always favors the challenger.
    if confidence_low > rule.practical_margin:
        return EvaluationDecision.WINNER
    if confidence_high < -rule.practical_margin:
        return EvaluationDecision.LOSS
    return EvaluationDecision.TIE


def derive_binary_comparison(actual: Sequence[int], baseline: Sequence[float], challenger: Sequence[float],
                             clusters: Sequence[str], rules: Sequence[MetricRule]) -> tuple[dict[str, float], ...]:
    """Derive summaries from predictions; callers cannot supply claimed differences."""
    if not actual or len(actual) != len(baseline) or len(actual) != len(challenger):
        raise ValueError("paired predictions must be nonempty and aligned")
    output = []
    for rule in rules:
        scorer = {"brier": brier_score, "log_loss": log_loss}.get(rule.name)
        if scorer is None:
            raise ValueError(f"unsupported binary metric: {rule.name}")
        base_score, challenger_score = scorer(actual, baseline), scorer(actual, challenger)
        base_rows = [(p-y)**2 if rule.name == "brier" else (-(math.log(p) if y else math.log1p(-p))) for y,p in zip(actual,baseline,strict=True)]
        challenger_rows = [(p-y)**2 if rule.name == "brier" else (-(math.log(p) if y else math.log1p(-p))) for y,p in zip(actual,challenger,strict=True)]
        point, low, high = clustered_mean_difference_interval(base_rows, challenger_rows, clusters,
                                                               confidence_level=rule.confidence_level)
        output.append({"name":rule.name,"baseline":base_score,"challenger":challenger_score,
                       "paired_difference":point,"confidence_low":low,"confidence_high":high})
    return tuple(output)
