import pytest

from app.services.evaluation.statistics import (
    bootstrap_interval,
    cluster_bootstrap_interval,
    percentile,
    rounded_interval,
    wilson_interval,
)


def test_percentile_interpolates_and_handles_empty_values():
    assert percentile([], 0.95) == 0.0
    assert percentile([1, 2, 3, 4], 0.5) == 2.5
    assert percentile([1, 2, 3, 4], 0.95) == pytest.approx(3.85)


def test_wilson_interval_does_not_claim_certainty_for_small_samples():
    lower, upper = wilson_interval(20, 20)
    assert 0.83 < lower < 0.84
    assert upper == 1.0
    assert wilson_interval(0, 0) == (0.0, 0.0)


def test_bootstrap_interval_is_reproducible():
    first = bootstrap_interval([0.0, 0.25, 0.5, 1.0], samples=500, seed=7)
    second = bootstrap_interval([0.0, 0.25, 0.5, 1.0], samples=500, seed=7)
    assert first == second
    assert rounded_interval(first) == [0.125, 0.7828]


def test_cluster_bootstrap_keeps_expression_variants_together():
    clusters = [[1.0, 1.0], [-1.0, -1.0], [0.0, 0.0]]

    first = cluster_bootstrap_interval(clusters, samples=500, seed=7)
    second = cluster_bootstrap_interval(clusters, samples=500, seed=7)

    assert first == second
    assert first[0] <= 0.0 <= first[1]
