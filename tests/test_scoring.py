"""Unit tests importing directly from `template.scoring` (single source of truth)."""

import pytest
from template.scoring import brier_skill_score, momentum_to_prob, sanitize_prob


def expected_score(guess: float, true_p: float) -> float:
    return (
        true_p * brier_skill_score(guess, True)
        + (1.0 - true_p) * brier_skill_score(guess, False)
    )


def test_camper_scores_zero():
    assert brier_skill_score(0.5, True) == 0.0
    assert brier_skill_score(0.5, False) == 0.0


def test_perfect_and_wrong_extreme_calls():
    assert brier_skill_score(1.0, True) == 1.0
    assert brier_skill_score(0.0, False) == 1.0
    assert brier_skill_score(1.0, False) == -3.0
    assert brier_skill_score(0.0, True) == -3.0


def test_strictly_proper_in_expectation():
    true_p = 0.52
    e_honest = expected_score(true_p, true_p)
    e_always_1 = expected_score(1.0, true_p)
    e_always_0 = expected_score(0.0, true_p)
    e_camper = expected_score(0.5, true_p)

    assert e_honest > e_camper == 0.0
    assert e_honest > e_always_1
    assert e_honest > e_always_0


def test_sanitize_prob_rejects_invalid():
    for bad in (-0.1, 1.1, float("nan"), float("inf"), float("-inf"), "abc"):
        with pytest.raises((TypeError, ValueError)):
            sanitize_prob(bad)


def test_momentum_to_prob_bounds():
    assert momentum_to_prob(10.0) == 0.95
    assert momentum_to_prob(-10.0) == 0.05
    assert pytest.approx(momentum_to_prob(0.0), rel=1e-6) == 0.5
