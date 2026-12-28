"""Unit tests importing real code from `template.scoring` and `neurons.validator`."""

import asyncio
import math
import time
from types import SimpleNamespace
import pytest
import bittensor as bt

from template.scoring import (
    CLUSTER_EPS,
    EMA_ALPHA,
    VOL_LOOKBACK_HOURS,
    WEIGHT_MARGIN,
    abs_log_return,
    brier_skill_score,
    causal_baseline_prob,
    cluster_sizes,
    compute_abs_log_returns,
    compute_weights,
    ensemble_forecast,
    extract_vol_features,
    fit_vol_logreg,
    predict_vol_prob,
    sanitize_prob,
    volatility_label,
)
from neurons import validator as val_mod
from neurons.validator import PredictionValidator, neuron_url, next_full_hour_ts
import verify as verify_mod
import report as report_mod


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

    # Burn UID fallback when no miner exceeds margin
    w_burn = compute_weights(
        {"owner": 0.0, "m1": 0.002, "m2": -0.01},
        ["owner", "m1", "m2"],
        margin=WEIGHT_MARGIN,
        burn_hotkey="owner",
    )
    assert w_burn == [1.0, 0.0, 0.0]

    # When a miner exceeds margin, burn UID gets 0.0
    w_miner = compute_weights(
        {"owner": 0.05, "m1": 0.020, "m2": 0.001},
        ["owner", "m1", "m2"],
        margin=WEIGHT_MARGIN,
        burn_hotkey="owner",
    )
    assert w_miner == [0.0, 1.0, 0.0]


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


def test_validator_burns_to_owner_uid_and_logs_verifiable_round(monkeypatch, tmp_path):
    """When no miner exceeds WEIGHT_MARGIN, validator.py burns weight=1.0 to owner UID 0 and writes public_rounds.jsonl."""
    v = PredictionValidator.__new__(PredictionValidator)
    v.wallet = SimpleNamespace(hotkey=SimpleNamespace(ss58_address="hk_owner"))
    v.netuid = 794
    v.network = "test"
    v.state_file = str(tmp_path / "state.json")
    v.rounds_log = str(tmp_path / "public_rounds.jsonl")
    v.rolling_score = {"hk_owner": 0.0, "hk_m1": 0.0, "hk_m2": 0.0}
    v.last_round_hour = {}

    now = time.time()
    past_168 = [0.01] * VOL_LOOKBACK_HOURS
    v.pending = {
        "round-burn-audit": {
            "asset": "BTCUSDT",
            "hour_start_ts": int(now) - 3610,
            "resolve_at": now - 10,
            "preds": {"hk_m1": 0.70, "hk_m2": 0.50},
            "active_hks": ["hk_owner", "hk_m1", "hk_m2"],
        }
    }
    fake_mg = {
        "owner_hotkey": "hk_owner",
        "hotkeys": ["hk_owner", "hk_m1", "hk_m2"],
        "axons": [{"ip": 0, "port": 0}] * 3,
    }
    v.subtensor = SimpleNamespace(read=lambda name, **kw: fake_mg)

    fake_oracle = lambda asset, hour_start, exchanges=("binance", "coinbase", "kraken"): (
        0.02,
        past_168,
        ("binance", "kraken"),
    )
    monkeypatch.setattr(val_mod, "get_hourly_volatility_series", fake_oracle)

    weight_calls = []
    monkeypatch.setattr(bt, "set_weights", lambda **kwargs: weight_calls.append(kwargs) or "ok")

    asyncio.run(v._resolve_and_score())

    expected_p_base = causal_baseline_prob(past_168)
    assert v.rolling_score["hk_m1"] == pytest.approx(EMA_ALPHA * brier_skill_score(0.70, True, baseline_prob=expected_p_base))
    assert v.rolling_score["hk_m1"] < WEIGHT_MARGIN

    # Burn UID (UID 0 == hk_owner) must receive 1.0 weight when no miner exceeds WEIGHT_MARGIN
    assert len(weight_calls) == 1
    assert weight_calls[0]["uids"] == [0, 1, 2]
    assert weight_calls[0]["weights"] == [1.0, 0.0, 0.0]

    # verify.py independently recomputes and passes on the logged public_rounds.jsonl
    res_ok = verify_mod.verify_file(v.rounds_log, oracle_fn=fake_oracle)
    assert res_ok["total"] == 1 and res_ok["passed"] == 1 and res_ok["failed"] == 0

    # Tampering a score in public_rounds.jsonl must be caught by verify.py
    tampered_path = tmp_path / "tampered.jsonl"
    rec = report_mod.load_rounds(v.rounds_log)[0]
    rec["scores"]["hk_m1"] = 0.999999
    tampered_path.write_text(val_mod.json.dumps(rec) + "\n", encoding="utf-8")
    res_bad = verify_mod.verify_file(str(tampered_path), oracle_fn=fake_oracle)
    assert res_bad["failed"] == 1

    # report.py summarizes sample size and per-miner metrics vs baseline
    summary = report_mod.summarize_rounds(report_mod.load_rounds(v.rounds_log))
    assert summary["total_rounds"] == 1
    assert summary["miners"]["hk_m1"]["n"] == 1
    assert summary["miners"]["hk_m1"]["mean_skill"] == pytest.approx(
        brier_skill_score(0.70, True, baseline_prob=expected_p_base), abs=1e-5
    )
    txt = report_mod.format_report(summary)
    assert "n=1 rounds (<200)" in txt


def test_sybil_cluster_splitting_blocks_clone_gain():
    """Model A + 10 jittered copies must share 1 cluster credit against independent Model B."""
    hks = ["owner", "model_A", "model_B"] + [f"copyA_{i}" for i in range(10)]
    scores = {hk: 0.030 for hk in hks}
    scores["owner"] = 0.0

    # 20 shared rounds: model_A and 10 copies differ by <=0.004; model_B differs by ~0.12
    pred_hist = {"model_A": {}, "model_B": {}}
    for i in range(10):
        pred_hist[f"copyA_{i}"] = {}
    for r in range(20):
        rid = f"r{r}"
        pA = 0.65 if r % 2 == 0 else 0.35
        pB = 0.53 if r % 2 == 0 else 0.47
        pred_hist["model_A"][rid] = pA
        pred_hist["model_B"][rid] = pB
        for i in range(10):
            pred_hist[f"copyA_{i}"][rid] = pA + ((i - 5) * 0.0005)

    sizes = cluster_sizes(pred_hist, hks[1:], eps=CLUSTER_EPS, min_overlap=10)
    assert sizes["model_A"] == 11
    assert sizes["model_B"] == 1

    w = dict(zip(hks, compute_weights(scores, hks, margin=WEIGHT_MARGIN, burn_hotkey="owner", pred_history=pred_hist)))
    cluster_A_total = w["model_A"] + sum(w[f"copyA_{i}"] for i in range(10))
    assert cluster_A_total == pytest.approx(0.5, abs=1e-4)
    assert w["model_B"] == pytest.approx(0.5, abs=1e-4)
    assert w["owner"] == 0.0


def test_consumer_forecast_api_and_ensemble():
    from fastapi.testclient import TestClient

    ens = ensemble_forecast(
        predictions={"m1": 0.70, "m2": 0.40},
        rolling_scores={"owner": 0.0, "m1": 0.030, "m2": 0.001},
        hotkeys=["owner", "m1", "m2"],
        margin=WEIGHT_MARGIN,
        burn_hotkey="owner",
    )
    assert ens["mode"] == "skill_weighted"
    assert ens["ensemble_prob_high_vol"] == 0.7
    assert ens["weighted_miners"] == 1

    v = PredictionValidator.__new__(PredictionValidator)
    v.wallet = SimpleNamespace(hotkey=SimpleNamespace(ss58_address="hk_owner"))
    v.netuid = 794
    v.network = "test"
    v.pending = {}
    v.rolling_score = {"m1": 0.030}
    v.latest_forecasts = {"BTCUSDT": {"round_id": "abc", "hour_start_ts": 1000, "resolve_at": 4600, **ens}}

    client = TestClient(v.build_consumer_app())
    r_h = client.get("/health")
    assert r_h.status_code == 200 and r_h.json()["netuid"] == 794
    r_f = client.get("/forecast")
    assert r_f.status_code == 200
    body = r_f.json()
    assert body["forecasts"]["BTCUSDT"]["ensemble_prob_high_vol"] == 0.7
    assert body["forecasts"]["BTCUSDT"]["mode"] == "skill_weighted"


def test_bad_baseline_camper_still_gets_zero_weight_and_forecast_fallback():
    """Even when the baseline is terribly wrong (giving 0.50 camper a high baseline-relative EMA),
    dual-EMA scoring keeps the camper at 0.0 weight, burns to owner UID, and /forecast falls back to baseline."""
    hks = ["owner", "camper_05"]
    ema_base = {"owner": 0.0, "camper_05": 0.0}
    ema_05 = {"owner": 0.0, "camper_05": 0.0}

    # Simulate 200 rounds where baseline predicts 0.15 on high_vol=True (terrible Brier = 0.7225 > 0.25)
    bad_base = 0.15
    for _ in range(200):
        s_base = brier_skill_score(0.50, True, baseline_prob=bad_base)
        s_05 = brier_skill_score(0.50, True, baseline_prob=0.5)
        ema_base["camper_05"] = EMA_ALPHA * s_base + (1.0 - EMA_ALPHA) * ema_base["camper_05"]
        ema_05["camper_05"] = EMA_ALPHA * s_05 + (1.0 - EMA_ALPHA) * ema_05["camper_05"]

    assert ema_base["camper_05"] > 0.10  # way above WEIGHT_MARGIN against bad baseline!
    assert ema_05["camper_05"] == 0.0    # exact 0.0 against constant 0.5!

    w = compute_weights(
        ema_base,
        hks,
        margin=WEIGHT_MARGIN,
        burn_hotkey="owner",
        rolling_scores_05=ema_05,
    )
    assert w == [1.0, 0.0]  # 100% burned to owner UID, 0.0 to camper!

    ens = ensemble_forecast(
        predictions={"camper_05": 0.50},
        rolling_scores=ema_base,
        hotkeys=hks,
        margin=WEIGHT_MARGIN,
        burn_hotkey="owner",
        rolling_scores_05=ema_05,
        baseline_prob=0.6123,
    )
    assert ens["mode"] == "baseline_fallback"
    assert ens["weighted_miners"] == 0
    assert ens["ensemble_prob_high_vol"] == 0.6123
