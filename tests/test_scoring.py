"""Unit tests importing real code from `template.scoring` and `neurons.validator`."""

import asyncio
import math
import time
from types import SimpleNamespace
import pytest
import bittensor as bt

from template.scoring import (
    EMA_ALPHA,
    VOL_LOOKBACK_HOURS,
    WEIGHT_MARGIN,
    abs_log_return,
    brier_skill_score,
    causal_baseline_prob,
    compute_abs_log_returns,
    compute_weights,
    extract_vol_features,
    fit_vol_logreg,
    predict_vol_prob,
    sanitize_prob,
    volatility_label,
)
from neurons import validator as val_mod
from neurons.validator import PredictionValidator, neuron_url, next_full_hour_ts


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
    scores = {"a": 0.030, "b": 0.003, "c": -0.010}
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
    assert len(extract_vol_features(rets)) == 5


def test_baseline_relative_scoring_and_copier_zero():
    # Build past 168 returns where last hour is high and same-hour-of-day is mostly high
    past = [0.005] * VOL_LOOKBACK_HOURS
    for idx in range(0, VOL_LOOKBACK_HOURS, 24):
        past[idx] = 0.020
    past[-1] = 0.025
    p_base = causal_baseline_prob(past)
    assert 0.50 < p_base <= 0.95

    # Copying the validator's baseline earns exact 0.0 on both outcomes
    assert brier_skill_score(p_base, True, baseline_prob=p_base) == 0.0
    assert brier_skill_score(p_base, False, baseline_prob=p_base) == 0.0

    # Strictly proper for arbitrary baseline_prob != 0.5
    true_p = 0.72
    e_honest = true_p * brier_skill_score(true_p, True, p_base) + (1 - true_p) * brier_skill_score(true_p, False, p_base)
    e_base = true_p * brier_skill_score(p_base, True, p_base) + (1 - true_p) * brier_skill_score(p_base, False, p_base)
    e_const05 = true_p * brier_skill_score(0.5, True, p_base) + (1 - true_p) * brier_skill_score(0.5, False, p_base)
    assert e_honest > e_base == 0.0
    assert e_honest > e_const05


def test_validator_helpers():
    assert EMA_ALPHA == 0.002
    assert WEIGHT_MARGIN == 0.004
    assert next_full_hour_ts(3601.0) == 7200
    assert neuron_url({"ip": "1.2.3.4", "port": 8091}, "http://127.0.0.1:8091") == "http://1.2.3.4:8091"
    # Chain storage returns IPv4 as uint32 int (1.2.3.4 == 16909060)
    assert neuron_url({"ip": 16909060, "port": 8091}, "http://127.0.0.1:8091") == "http://1.2.3.4:8091"
    assert neuron_url({"ip": 0, "port": 0}, "http://127.0.0.1:8091") == "http://127.0.0.1:8091"


def test_validator_skips_set_weights_when_all_weights_zero(monkeypatch, tmp_path):
    """When every miner's EMA is <= WEIGHT_MARGIN, validator.py must NOT call bt.set_weights."""
    v = PredictionValidator.__new__(PredictionValidator)
    v.wallet = SimpleNamespace(hotkey=SimpleNamespace(ss58_address="hk_val"))
    v.netuid = 99
    v.network = "test"
    v.rolling_score = {"hk_m1": 0.0, "hk_m2": 0.0}
    v.last_round_hour = {}

    now = time.time()
    v.pending = {
        "round-zero-test": {
            "asset": "BTCUSDT",
            "hour_start_ts": int(now) - 3610,
            "resolve_at": now - 10,
            "preds": {"hk_m1": 0.70, "hk_m2": 0.50},
            "active_hks": ["hk_m1", "hk_m2"],
        }
    }
    fake_mg = {
        "hotkeys": ["hk_m1", "hk_m2"],
        "axons": [{"ip": 0, "port": 0}, {"ip": 0, "port": 0}],
    }
    v.subtensor = SimpleNamespace(read=lambda name, **kw: fake_mg)

    # Single resolved round: even a good call (0.70 on high vol -> score +0.64)
    # gives EMA = 0.002 * 0.64 = 0.00128 < WEIGHT_MARGIN (0.006), so all weights are 0.0.
    monkeypatch.setattr(val_mod, "STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setattr(
        val_mod,
        "get_hourly_volatility_series",
        lambda asset, hour_start: (0.02, [0.01] * VOL_LOOKBACK_HOURS, ("binance", "kraken")),
    )

    called = {"count": 0}
    monkeypatch.setattr(bt, "set_weights", lambda **kwargs: called.__setitem__("count", called["count"] + 1))

    asyncio.run(v._resolve_and_score())

    expected_p_base = causal_baseline_prob([0.01] * VOL_LOOKBACK_HOURS)
    assert v.rolling_score["hk_m1"] == pytest.approx(EMA_ALPHA * brier_skill_score(0.70, True, baseline_prob=expected_p_base))
    assert v.rolling_score["hk_m1"] < WEIGHT_MARGIN
    assert compute_weights(v.rolling_score, ["hk_m1", "hk_m2"], margin=WEIGHT_MARGIN) == [0.0, 0.0]
    assert called["count"] == 0
