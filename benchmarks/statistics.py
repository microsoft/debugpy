# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root.

"""Deterministic bootstrap summaries and conservative opt-in decisions."""

import math
import random
import statistics


def percentile(values, fraction):
    ordered = sorted(values)
    if not ordered or not all(math.isfinite(x) and x > 0 for x in ordered):
        raise ValueError("Timing samples must be finite and positive.")
    position = (len(ordered) - 1) * fraction
    lower, upper = math.floor(position), math.ceil(position)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def summarize(values, seed=0):
    median = percentile(values, 0.5)
    rng = random.Random(seed)
    medians = [
        statistics.median(rng.choices(values, k=len(values))) for _ in range(2000)
    ]
    return {
        "count": len(values),
        "median_ns": median,
        "p90_ns": percentile(values, 0.9),
        "p95_ns": percentile(values, 0.95),
        "p99_ns": percentile(values, 0.99),
        "median_ci95_ns": [percentile(medians, 0.025), percentile(medians, 0.975)],
        "relative_spread": (percentile(values, 0.9) - percentile(values, 0.1)) / median,
    }


def ratio(baseline, candidate, seed=0, *, paired=False):
    rng = random.Random(seed)
    if paired:
        pairs = list(zip(baseline, candidate, strict=True))
        draws = [
            tuple(map(statistics.median, zip(*rng.choices(pairs, k=len(pairs)))))
            for _ in range(2000)
        ]
    else:
        draws = [
            (
                statistics.median(rng.choices(baseline, k=len(baseline))),
                statistics.median(rng.choices(candidate, k=len(candidate))),
            )
            for _ in range(2000)
        ]
    ratios = [candidate / baseline for baseline, candidate in draws]
    differences = [candidate - baseline for baseline, candidate in draws]
    difference_quantiles = statistics.quantiles(differences, n=40, method="inclusive")
    return {
        "median_ratio": statistics.median(candidate) / statistics.median(baseline),
        "ci95": [percentile(ratios, 0.025), percentile(ratios, 0.975)],
        "median_difference_ns": statistics.median(candidate)
        - statistics.median(baseline),
        "difference_ci95_ns": [difference_quantiles[0], difference_quantiles[-1]],
    }


def verdict(
    baseline,
    candidate,
    comparison,
    *,
    slowdown,
    minimum_effect_ns,
    max_spread,
    controls_stable,
    minimum_samples=20,
):
    if not controls_stable:
        return "unstable_controls"
    if min(len(baseline), len(candidate)) < minimum_samples:
        return "insufficient_samples"
    for values in (baseline, candidate):
        spread = (percentile(values, 0.9) - percentile(values, 0.1)) / percentile(
            values, 0.5
        )
        if spread > max_spread:
            return "unstable_samples"
    if (
        comparison["ci95"][0] > slowdown
        and comparison["difference_ci95_ns"][0] >= minimum_effect_ns
    ):
        return "regression"
    if (
        comparison["ci95"][1] <= slowdown
        or comparison["difference_ci95_ns"][1] < minimum_effect_ns
    ):
        return "within_threshold"
    return "inconclusive_interval"
