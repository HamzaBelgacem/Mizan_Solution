import pytest

from mizan.stats import mean, paired_bootstrap_ci, percentile


def test_mean_and_empty():
    assert mean([1, 2, 3]) == 2
    assert mean([]) == 0.0


def test_percentile_interpolates():
    assert percentile([1, 2, 3, 4, 5], 0.5) == 3
    assert percentile([0, 10], 0.5) == 5
    assert percentile([0, 10], 0.95) == 9.5
    assert percentile([7], 0.95) == 7
    assert percentile([], 0.5) == 0.0


def test_bootstrap_is_deterministic_for_a_seed():
    diffs = [0.0, -1.0, 0.0, 0.0, -1.0, 0.0, 0.0, 0.0]
    assert paired_bootstrap_ci(diffs, seed=1) == paired_bootstrap_ci(diffs, seed=1)


def test_bootstrap_constant_differences_have_zero_width():
    point, lo, hi = paired_bootstrap_ci([-0.2] * 10)
    assert point == pytest.approx(-0.2)
    assert lo == pytest.approx(point) and hi == pytest.approx(point)


def test_bootstrap_interval_contains_the_point_estimate():
    diffs = [0.1, -0.3, 0.0, 0.2, -0.1, 0.0, 0.05, -0.2, 0.0, 0.1]
    point, lo, hi = paired_bootstrap_ci(diffs)
    assert lo <= point <= hi
    assert lo < hi


def test_bootstrap_empty_input():
    assert paired_bootstrap_ci([]) == (0.0, 0.0, 0.0)


def test_more_data_gives_a_tighter_interval():
    small = [1.0, 0.0] * 5
    large = [1.0, 0.0] * 100
    _, lo_s, hi_s = paired_bootstrap_ci(small)
    _, lo_l, hi_l = paired_bootstrap_ci(large)
    assert (hi_l - lo_l) < (hi_s - lo_s)
