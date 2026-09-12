"""Calibration evidence over complete cohorts, with whole-cluster uncertainty.

All helpers return JSON-safe dictionaries with ``status``, ``rows``, ``clusters``
and ``bins`` or ``bands``. A confidence interval entirely inside the declared
tolerance passes; one entirely outside fails; unresolved evidence is insufficient.
Survival weights are inverse censoring probabilities supplied by the caller's
validated training-only fitter, not a substitute for that provenance boundary.
"""
from __future__ import annotations

import math
import random
from collections import defaultdict
from collections.abc import Sequence


def _check(values, clusters, minimum_support, minimum_clusters, tolerance, replicates):
    if not values or len(values) != len(clusters):
        raise ValueError("calibration requires aligned nonempty rows and clusters")
    if any(not math.isfinite(x) for x in values) or any(not isinstance(c, str) or not c for c in clusters):
        raise ValueError("calibration requires finite values and named clusters")
    if (minimum_support < 1 or minimum_clusters < 2 or replicates < 100
            or not math.isfinite(tolerance) or not 0 <= tolerance <= 1):
        raise ValueError("invalid calibration support, tolerance, or resampling policy")


def _quantile(values, probability):
    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    lower = math.floor(position)
    upper = math.ceil(position)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def _diagnostic(residuals, clusters, minimum_support, minimum_clusters, tolerance, replicates, seed):
    n = len(residuals)
    grouped = defaultdict(list)
    for residual, cluster in zip(residuals, clusters, strict=True):
        grouped[cluster].append(residual)
    result = {"rows": n, "clusters": len(grouped),
              "difference": math.fsum(residuals) / n if n else None,
              "confidence_interval": None, "confidence_level": 0.95,
              "status": "insufficient_support"}
    if n < minimum_support or len(grouped) < minimum_clusters:
        return result
    rng = random.Random(seed)
    keys = sorted(grouped)
    draws = []
    for _ in range(replicates):
        sample = [value for key in rng.choices(keys, k=len(keys)) for value in grouped[key]]
        draws.append(math.fsum(sample) / len(sample))
    lo, hi = _quantile(draws, .025), _quantile(draws, .975)
    result["confidence_interval"] = [lo, hi]
    result["status"] = ("pass" if -tolerance <= lo <= hi <= tolerance
                        else "regression" if lo > tolerance or hi < -tolerance
                        else "insufficient_support")
    return result


def _overall(items):
    states = {item["status"] for item in items}
    return ("regression" if "regression" in states else
            "insufficient_support" if not states or "insufficient_support" in states else "pass")


def _mean_interval(values, clusters, replicates, seed):
    """Bootstrap the statistic itself; residual intervals are not coverage CIs."""
    grouped = defaultdict(list)
    for value, cluster in zip(values, clusters, strict=True):
        grouped[cluster].append(value)
    keys = sorted(grouped)
    rng = random.Random(seed)
    draws = []
    for _ in range(replicates):
        sample = [value for key in rng.choices(keys, k=len(keys)) for value in grouped[key]]
        draws.append(math.fsum(sample) / len(sample))
    return [_quantile(draws, .025), _quantile(draws, .975)]


def _binned(observed, predicted, probabilities, clusters, *, minimum_bin_size,
            minimum_clusters, tolerance, bins, replicates, seed):
    _check(observed, clusters, minimum_bin_size, minimum_clusters, tolerance, replicates)
    if not isinstance(bins, int) or bins < 2:
        raise ValueError("at least two fixed probability bins are required")
    if len(predicted) != len(observed) or len(probabilities) != len(observed):
        raise ValueError("calibration quantities must align")
    if any(not math.isfinite(p) or not 0 <= p <= 1 for p in probabilities) or any(not math.isfinite(p) for p in predicted):
        raise ValueError("invalid calibration probabilities or contributions")
    groups = defaultdict(list)
    for index, probability in enumerate(probabilities):
        groups[min(bins - 1, int(probability * bins))].append(index)
    evidence = []
    for group, indices in sorted(groups.items()):
        diagnostic = _diagnostic([observed[i] - predicted[i] for i in indices],
                                 [clusters[i] for i in indices], minimum_bin_size,
                                 minimum_clusters, tolerance, replicates, seed + group)
        evidence.append({"bin": group, "lower": group / bins, "upper": (group + 1) / bins,
                         "observed": math.fsum(observed[i] for i in indices) / len(indices),
                         "predicted": math.fsum(predicted[i] for i in indices) / len(indices),
                         **diagnostic})
    return {"status": _overall(evidence), "rows": len(observed), "clusters": len(set(clusters)),
            "bin_count": bins, "bins": evidence, "empty_bins": sorted(set(range(bins)) - set(groups)),
            "method": "fixed_probability_bins_cluster_bootstrap_v1"}


def binary_calibration(actual: Sequence[int], probabilities: Sequence[float], clusters: Sequence[str], *,
                       minimum_bin_size: int, minimum_clusters: int, tolerance: float,
                       bins: int = 10, replicates: int = 500, seed: int = 17) -> dict:
    if any(y not in (0, 1) for y in actual):
        raise ValueError("binary calibration requires observed zero/one outcomes")
    return _binned(actual, probabilities, probabilities, clusters, minimum_bin_size=minimum_bin_size,
                   minimum_clusters=minimum_clusters, tolerance=tolerance, bins=bins, replicates=replicates, seed=seed)


def interval_calibration(actual: Sequence[float], samples: Sequence[Sequence[float]], clusters: Sequence[str], *,
                         minimum_support: int, minimum_clusters: int, tolerance: float,
                         bands=(50, 80, 95), replicates: int = 500, seed: int = 17) -> dict:
    """Compare coverage to attainable empirical interval mass (handles count ties).

    Nominal levels and observed coverage are both reported. For discrete predictive
    draws, central intervals can necessarily cover more than their nominal level;
    the calibration residual uses their actual predicted mass, never fake jitter.
    """
    _check(actual, clusters, minimum_support, minimum_clusters, tolerance, replicates)
    if tuple(bands) != (50, 80, 95) or len(actual) != len(samples):
        raise ValueError("aligned samples and frozen 50/80/95 bands are required")
    if any(not draws or any(not math.isfinite(x) for x in draws) for draws in samples):
        raise ValueError("each outcome needs nonempty finite predictive draws")
    evidence = []
    for band in bands:
        alpha = (1 - band / 100) / 2
        bounds = [(_quantile(draws, alpha), _quantile(draws, 1 - alpha)) for draws in samples]
        covered = [float(lo <= value <= hi) for value, (lo, hi) in zip(actual, bounds, strict=True)]
        masses = [sum(lo <= value <= hi for value in draws) / len(draws)
                  for draws, (lo, hi) in zip(samples, bounds, strict=True)]
        widths = [hi - lo for lo, hi in bounds]
        supported = len(actual) >= minimum_support and len(set(clusters)) >= minimum_clusters
        evidence.append({"nominal_coverage": band / 100,
                         "observed_coverage": math.fsum(covered) / len(actual),
                         "observed_coverage_interval": _mean_interval(covered, clusters, replicates, seed + band) if supported else None,
                         "predicted_interval_mass": math.fsum(masses) / len(actual),
                         "predicted_interval_mass_interval": _mean_interval(masses, clusters, replicates, seed + band) if supported else None,
                         "mean_width": math.fsum(widths) / len(actual),
                         "mean_width_interval": _mean_interval(widths, clusters, replicates, seed + band) if supported else None,
                         **_diagnostic([a - b for a, b in zip(covered, masses, strict=True)], clusters,
                                       minimum_support, minimum_clusters, tolerance, replicates, seed + band)})
    return {"status": _overall(evidence), "rows": len(actual), "clusters": len(set(clusters)),
            "bands": evidence, "method": "empirical_central_interval_mass_cluster_bootstrap_v1"}


def survival_horizon_calibration(event_times: Sequence[float], event_observed: Sequence[bool],
                                 survival_probabilities: Sequence[float], clusters: Sequence[str], *,
                                 horizon: float, event_weights: Sequence[float], horizon_weights: Sequence[float],
                                 minimum_bin_size: int, minimum_clusters: int, tolerance: float,
                                 bins: int = 10, replicates: int = 500, seed: int = 17) -> dict:
    """IPCW calibration residual w*(I(T>=tau)-S(tau)), retaining censored rows.

    event_weights/horizon_weights are INVERSE censoring survival probabilities
    from the validated training fitter. Known early censoring contributes zero,
    while its row remains in the bin and cohort denominators.
    """
    if not math.isfinite(horizon) or horizon <= 0:
        raise ValueError("survival horizon must be finite and positive")
    n = len(event_times)
    if not n or any(len(values) != n for values in (event_observed, survival_probabilities, clusters, event_weights, horizon_weights)):
        raise ValueError("survival calibration inputs must align")
    observed, predicted = [], []
    for time, event, probability, ew, hw in zip(event_times, event_observed, survival_probabilities, event_weights, horizon_weights, strict=True):
        if not math.isfinite(time) or time < 0 or not isinstance(event, bool):
            raise ValueError("known finite event/censor time and boolean status required")
        if not all(math.isfinite(w) and w >= 1 for w in (ew, hw)):
            raise ValueError("inverse censoring weights must be finite and at least one")
        weight = ew if event and time < horizon else hw if time >= horizon else 0.0
        observed.append(weight * float(time >= horizon))
        predicted.append(weight * probability)
    result = _binned(observed, predicted, survival_probabilities, clusters,
                     minimum_bin_size=minimum_bin_size, minimum_clusters=minimum_clusters,
                     tolerance=tolerance, bins=bins, replicates=replicates, seed=seed)
    result["method"] = "ipcw_survival_probability_bins_cluster_bootstrap_v1"
    result["horizon"] = horizon
    result["early_censored_rows"] = sum(not event and time < horizon for time, event in zip(event_times, event_observed, strict=True))
    return result
