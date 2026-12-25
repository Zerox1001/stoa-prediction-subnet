"""Unit tests importing real code from `template.scoring` and `neurons.validator`."""

import math
from types import SimpleNamespace
import pytest

from template.scoring import (
    EMA_ALPHA,
    VOL_LOOKBACK_HOURS,
    WEIGHT_MARGIN,
    abs_log_return,
    brier_skill_score,
    compute_abs_log_returns,
    compute_weights,
    extract_vol_features,
    fit_vol_logreg,
    predict_vol_prob,
    sanitize_prob,
    volatility_label,
)
from neurons.validator import neuron_url, next_full_hour_ts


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
    assert e_honest > expected_score(0.5, true_p) == 0.0
    assert e_honest > expected_score(1.0, true_p)
    assert e_honest > expected_score(0.0, true_p)


def test_sanitize_prob_rejects_invalid():
    for bad in (-0.1, 1.1, float("nan"), float("inf"), float("-inf"), "abc"):
        with pytest.raises((TypeError, ValueError)):
            sanitize_prob(bad)


def test_volatility_label_and_tie_skip():
    past = [0.01] * VOL_LOOKBACK_HOURS
    assert volatility_label(0.02, past) is True
    assert volatility_label(0.005, past) is False
    assert volatility_label(0.01, past) is None  # exact tie skipped


def test_compute_weights_with_margin():
    scores = {"a": 0.030, "b": 0.005, "c": -0.010}
    w = compute_weights(scores, ["a", "b", "c"], margin=WEIGHT_MARGIN)
    assert w == [1.0, 0.0, 0.0]
    assert compute_weights({"a": 0.002}, ["a"], margin=WEIGHT_MARGIN) == [0.0]


def test_logreg_fit_and_predict_bounds():
    # Synthetic alternating volatility clusters (strictly positive closes)
    closes = [100.0]
    for i in range(400):
        step = 0.02 if (i // 12) % 2 == 0 else 0.002
        closes.append(closes[-1] * math.exp(step if i % 2 == 0 else -step))
    weights = fit_vol_logreg(closes, lookback=VOL_LOOKBACK_HOURS)
    rets = compute_abs_log_returns(closes)
    p = predict_vol_prob(rets, weights, lookback=VOL_LOOKBACK_HOURS)
    assert 0.05 <= p <= 0.95
    assert abs_log_return(100.0, 100.0) == 0.0
    assert len(extract_vol_features(rets)) == 4


def test_validator_helpers():
    assert EMA_ALPHA == 0.002
    assert WEIGHT_MARGIN == 0.006
    assert next_full_hour_ts(3601.0) == 7200
    n_onchain = SimpleNamespace(axon=SimpleNamespace(ip="1.2.3.4", port=8091))
    assert neuron_url(n_onchain, "http://127.0.0.1:8091") == "http://1.2.3.4:8091"
    n_empty = SimpleNamespace(axon=SimpleNamespace(ip="0.0.0.0", port=0))
    assert neuron_url(n_empty, "http://127.0.0.1:8091") == "http://127.0.0.1:8091"
