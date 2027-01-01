"""Unit tests importing real code from `template.scoring` and `neurons.validator`."""

import asyncio
import json
import logging
import math
import os
import time
from types import SimpleNamespace
import pytest
import bittensor as bt
import httpx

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
    # Build past 168 returns (ending at cutoff = hour_start - 3600) where last known hour is high
    # and target-hour-of-day (offset = HORIZON_GAP_HOURS = 1) is mostly high
    from template.scoring import HORIZON_GAP_HOURS
    past = [0.005] * VOL_LOOKBACK_HOURS
    for idx in range(HORIZON_GAP_HOURS, VOL_LOOKBACK_HOURS, 24):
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
    past_169 = [0.01] * (VOL_LOOKBACK_HOURS + 1)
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

    fake_oracle = lambda asset, hour_start, exchanges=("binance", "coinbase", "kraken"), horizon_gap=0: (
        0.02,
        past_169 if horizon_gap > 0 else past_169[-VOL_LOOKBACK_HOURS:],
        ("binance", "kraken"),
    )
    monkeypatch.setattr(val_mod, "get_hourly_volatility_series", fake_oracle)

    weight_calls = []
    monkeypatch.setattr(bt, "set_weights", lambda **kwargs: weight_calls.append(kwargs) or "ok")

    asyncio.run(v._resolve_and_score())

    expected_p_base = causal_baseline_prob(past_169[:VOL_LOOKBACK_HOURS])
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


def test_cutoff_blocks_post_cutoff_candles_for_baseline_and_miner():
    """Mutating any candle closing AFTER info_cutoff_ts (hour_start - 3600) must NOT change
    either the validator's baseline or the miner's live forecast."""
    import math
    from neurons import miner as miner_mod
    from template.scoring import HORIZON_GAP_HOURS, extract_vol_features, info_cutoff_ts

    hour_start = 1798500000  # divisible by 3600
    cutoff = info_cutoff_ts(hour_start, HORIZON_GAP_HOURS)
    assert cutoff == hour_start - 3600

    # Build 300 closed hourly candles: open_ts from hour_start - 300*3600 up to hour_start - 3600
    # Candle with open_ts = hour_start - 3600 closes at hour_start (AFTER cutoff!).
    base_candles = {}
    price = 100.0
    for i in range(300):
        open_ts = hour_start - (300 - i) * 3600
        # Deterministic varying returns
        step = 0.002 + 0.004 * ((i % 24) == 14) + 0.001 * (i % 5)
        price *= math.exp(step if i % 2 == 0 else -step)
        base_candles[open_ts] = price

    mutated_candles = dict(base_candles)
    # Extreme 50x spike on the post-cutoff candle [hour_start - 3600, hour_start]
    mutated_candles[hour_start - 3600] = base_candles[hour_start - 3600] * 50.0

    def make_fetcher(cmap):
        def _fetch(asset, before_ts, limit):
            # Only candles with close_ts = open_ts + 3600 <= before_ts
            ordered = [cmap[t] for t in sorted(cmap) if t + 3600 <= int(before_ts)]
            return ordered[-limit:]
        return _fetch

    # 1. Miner forecast must be 100% invariant to post-cutoff candle even when queried at hour_start - 60
    miner_mod.STATE["model_cache"].clear()
    p_clean = miner_mod.forecast_high_vol(
        "BTCUSDT", hour_start, now_ts=hour_start - 60, fetcher=make_fetcher(base_candles)
    )
    miner_mod.STATE["model_cache"].clear()
    p_mutated = miner_mod.forecast_high_vol(
        "BTCUSDT", hour_start, now_ts=hour_start - 60, fetcher=make_fetcher(mutated_candles)
    )
    assert p_clean == p_mutated

    # 2. Validator baseline using past_rets[:VOL_LOOKBACK_HOURS] (horizon_gap=1) must also be 100% invariant
    def past_rets_from(cmap):
        # 169 past returns: closes from hour_start - 170*3600 .. hour_start - 3600 (170 closes -> 169 returns)
        req = [hour_start - (170 - i) * 3600 for i in range(170)]
        return compute_abs_log_returns([cmap[t] for t in req])

    r_clean = past_rets_from(base_candles)
    r_mutated = past_rets_from(mutated_candles)
    assert len(r_clean) == VOL_LOOKBACK_HOURS + HORIZON_GAP_HOURS
    # The last element (post-cutoff hour) changed drastically, but [:168] (pre-cutoff) is untouched
    assert r_clean[-1] != r_mutated[-1]
    base_clean = causal_baseline_prob(r_clean[:VOL_LOOKBACK_HOURS], horizon_gap=HORIZON_GAP_HOURS)
    base_mutated = causal_baseline_prob(r_mutated[:VOL_LOOKBACK_HOURS], horizon_gap=HORIZON_GAP_HOURS)
    assert base_clean == base_mutated


def test_training_and_live_features_match_at_cutoff():
    """Features constructed during training for target hour t must exactly match live
    features fetched strictly before info_cutoff_ts, and hod_rate must target hour t (not t-1)."""
    import math
    from template.scoring import HORIZON_GAP_HOURS, extract_vol_features, info_cutoff_ts

    # Create 220 hourly closes where ONLY hours with (idx % 24 == 7) have huge volatility
    closes = [100.0]
    for i in range(220):
        ret = 0.05 if (i % 24 == 7) else 0.001
        closes.append(closes[-1] * math.exp(ret))
    rets = compute_abs_log_returns(closes)

    # Pick a target index t with t % 24 == 7 (high-vol UTC hour)
    t = 199  # 199 % 24 == 7
    assert t % 24 == 7
    gap = HORIZON_GAP_HOURS

    # Training slice for target t: past_at_cutoff = rets[t - 168 - gap : t - gap]
    train_past = rets[t - VOL_LOOKBACK_HOURS - gap : t - gap]
    train_feats = extract_vol_features(train_past, lookback=VOL_LOOKBACK_HOURS, horizon_gap=gap)

    # Live slice at cutoff_ts = hour_start - 3600: closes strictly up to index (t - gap) inclusive
    # (since rets[k] = |log(closes[k+1]/closes[k])|, returns up to rets[t - gap - 1] need closes[:t - gap + 1])
    live_closes = closes[: t - gap + 1]
    live_rets = compute_abs_log_returns(live_closes)
    live_feats = extract_vol_features(live_rets, lookback=VOL_LOOKBACK_HOURS, horizon_gap=gap)

    assert len(train_feats) == len(live_feats) == 5
    for a, b in zip(train_feats, live_feats):
        assert a == pytest.approx(b, abs=1e-12)

    # Verify hod_rate feature (index 4 = hod_rate - 0.5) sees ALL 7 spikes at hour t (7+1)/(7+2) - 0.5 = +0.3889
    expected_hod = (7.0 + 1.0) / (7.0 + 2.0) - 0.5
    assert live_feats[4] == pytest.approx(expected_hod, abs=1e-9)

    # And for t+1 (quiet hour, (t+1)%24 == 8), hod_rate must be LOW: (0+1)/(7+2) - 0.5 = -0.3889
    t_quiet = t + 1
    quiet_past = rets[t_quiet - VOL_LOOKBACK_HOURS - gap : t_quiet - gap]
    quiet_feats = extract_vol_features(quiet_past, lookback=VOL_LOOKBACK_HOURS, horizon_gap=gap)
    assert quiet_feats[4] == pytest.approx((0.0 + 1.0) / (7.0 + 2.0) - 0.5, abs=1e-9)


def test_verify_supports_both_old_and_new_cutoff_rules():
    """verify.verify_record must verify legacy records (horizon_gap=0) and new records (horizon_gap=1)."""
    from verify import verify_record
    from template.scoring import HORIZON_GAP_HOURS, info_cutoff_ts

    # Deterministic 169 past returns + 1 target return
    past_169 = [0.002 + 0.0001 * (i % 13) for i in range(169)]
    next_ret = 0.015  # clearly high_vol=True

    def mock_oracle(asset, hour_start, exchanges=(), horizon_gap=0):
        if horizon_gap > 0:
            return next_ret, past_169, tuple(exchanges)
        return next_ret, past_169[-VOL_LOOKBACK_HOURS:], tuple(exchanges)

    hour_start = 1798500000
    # 1. Old-rule record (no horizon_gap_hours)
    p_base_old = causal_baseline_prob(past_169[-VOL_LOOKBACK_HOURS:], horizon_gap=0)
    old_rec = {
        "round_id": "old-1",
        "asset": "BTCUSDT",
        "hour_start_ts": hour_start,
        "resolve_at": hour_start + 3600,
        "sources": ["coinbase", "kraken"],
        "outcome": True,
        "baseline_prob": round(p_base_old, 6),
        "predictions": {"hk1": 0.60},
        "scores": {"hk1": round(brier_skill_score(0.60, True, p_base_old), 6)},
        "scores_05": {"hk1": round(brier_skill_score(0.60, True, 0.5), 6)},
    }
    ok_old, errs_old = verify_record(old_rec, oracle_fn=mock_oracle)
    assert ok_old, errs_old

    # 2. New-rule record (horizon_gap_hours=1)
    p_base_new = causal_baseline_prob(past_169[:VOL_LOOKBACK_HOURS], horizon_gap=HORIZON_GAP_HOURS)
    new_rec = {
        "round_id": "new-1",
        "asset": "BTCUSDT",
        "hour_start_ts": hour_start,
        "cutoff_ts": info_cutoff_ts(hour_start, HORIZON_GAP_HOURS),
        "horizon_gap_hours": HORIZON_GAP_HOURS,
        "resolve_at": hour_start + 3600,
        "sources": ["coinbase", "kraken"],
        "outcome": True,
        "baseline_prob": round(p_base_new, 6),
        "predictions": {"hk1": 0.60},
        "scores": {"hk1": round(brier_skill_score(0.60, True, p_base_new), 6)},
        "scores_05": {"hk1": round(brier_skill_score(0.60, True, 0.5), 6)},
    }
    ok_new, errs_new = verify_record(new_rec, oracle_fn=mock_oracle)
    assert ok_new, errs_new


def test_forecast_uses_target_hour_cutoff_baseline(monkeypatch, tmp_path):
    """When issuing a round, validator.forward() computes the baseline for the SAME
    target hour at info_cutoff_ts (ignoring any stale latest_baseline), keeps it with
    the pending round, and serves it in GET /forecast."""
    from fastapi.testclient import TestClient
    from template.scoring import HORIZON_GAP_HOURS, info_cutoff_ts

    v = PredictionValidator.__new__(PredictionValidator)
    v.wallet = SimpleNamespace(hotkey=SimpleNamespace(ss58_address="hk_owner"))
    v.netuid = 794
    v.network = "test"
    v.state_file = str(tmp_path / "state.json")
    v.rounds_log = str(tmp_path / "public_rounds.jsonl")
    v.rolling_score = {"hk_owner": 0.0, "hk_m1": 0.0}
    v.rolling_score_05 = {"hk_owner": 0.0, "hk_m1": 0.0}
    v.last_round_hour = {}
    v.pending = {}
    v.asset_idx = 0
    v.miner_url = None
    v.miner_urls = {"hk_m1": "http://127.0.0.1:9999"}
    # Deliberately set a stale previous-hour baseline to verify it is NOT used!
    v.latest_baseline = {"BTCUSDT": 0.1111}

    fake_mg = {
        "owner_hotkey": "hk_owner",
        "hotkeys": ["hk_owner", "hk_m1"],
        "axons": [{"ip": 0, "port": 0}, {"ip": 0, "port": 0}],
    }
    v.subtensor = SimpleNamespace(read=lambda name, **kw: fake_mg)

    async def fake_sleep(_s):
        return None

    async def fake_query(client, url, miner_hk, body):
        req_id = json.loads(body.decode("utf-8"))["request_id"]
        return {"request_id": req_id, "prob_high_vol": 0.62}

    seen_calls = []

    def fake_cutoff_base(asset, hour_start, lookback=VOL_LOOKBACK_HOURS, exchanges=(), horizon_gap=HORIZON_GAP_HOURS):
        seen_calls.append((asset, hour_start, horizon_gap))
        return 0.6183

    monkeypatch.setattr(val_mod.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(v, "_query_miner", fake_query)
    monkeypatch.setattr(val_mod, "get_cutoff_baseline_prob", fake_cutoff_base)

    asyncio.run(v.forward())

    assert len(seen_calls) == 1
    asset, hs, gap = seen_calls[0]
    assert asset == "BTCUSDT"
    assert gap == HORIZON_GAP_HOURS
    expected_cutoff = info_cutoff_ts(hs, HORIZON_GAP_HOURS)

    # Kept with pending round
    assert len(v.pending) == 1
    round_data = next(iter(v.pending.values()))
    assert round_data["hour_start_ts"] == hs
    assert round_data["cutoff_ts"] == expected_cutoff
    assert round_data["horizon_gap_hours"] == HORIZON_GAP_HOURS
    assert round_data["baseline_prob"] == pytest.approx(0.6183)

    # Served in GET /forecast (not stale 0.1111!)
    client = TestClient(v.build_consumer_app())
    r = client.get("/forecast")
    assert r.status_code == 200
    fc = r.json()["forecasts"]["BTCUSDT"]
    assert fc["hour_start_ts"] == hs
    assert fc["cutoff_ts"] == expected_cutoff
    assert fc["horizon_gap_hours"] == HORIZON_GAP_HOURS
    assert fc["baseline_prob"] == pytest.approx(0.6183)
    assert fc["ensemble_prob_high_vol"] == pytest.approx(0.6183)
    assert fc["mode"] == "baseline_fallback"


def test_ohlcv_9feat_cutoff_blocks_post_cutoff_candle():
    """Mutating open/high/low/close/volume of any candle closing AFTER info_cutoff_ts
    must NOT change the 9-feature OHLCV miner's live forecast."""
    import math
    from neurons import miner as miner_mod
    from template.scoring import HORIZON_GAP_HOURS, info_cutoff_ts

    # 2026-12-26 00:00:00 UTC (Saturday — divisible by 3600)
    hour_start = 1798243200
    assert info_cutoff_ts(hour_start, HORIZON_GAP_HOURS) == hour_start - 3600

    base_bars = {}
    price = 100.0
    for i in range(300):
        open_ts = hour_start - (300 - i) * 3600
        step = 0.002 + 0.005 * ((i % 24) == 10) + 0.001 * (i % 5)
        nxt = price * math.exp(step if i % 2 == 0 else -step)
        high = max(price, nxt) * (1.0 + 0.003 * (1 + (i % 4)))
        low = min(price, nxt) * (1.0 - 0.003 * (1 + (i % 3)))
        vol = 100.0 + 25.0 * (i % 7)
        base_bars[open_ts] = (open_ts, price, high, low, nxt, vol)
        price = nxt

    mutated_bars = dict(base_bars)
    # Extreme mutation on the post-cutoff candle [hour_start - 3600, hour_start]
    t_post = hour_start - 3600
    b = base_bars[t_post]
    mutated_bars[t_post] = (t_post, b[1], b[2] * 500.0, b[3] * 0.01, b[4] * 50.0, b[5] * 10000.0)

    def make_fetcher(bmap):
        def _fetch(asset, before_ts, limit):
            ordered = [bmap[t] for t in sorted(bmap) if t + 3600 <= int(before_ts)]
            return ordered[-limit:]
        return _fetch

    miner_mod.STATE["model_cache"].clear()
    p_clean = miner_mod.forecast_high_vol(
        "BTCUSDT", hour_start, now_ts=hour_start - 60, fetcher=make_fetcher(base_bars)
    )
    miner_mod.STATE["model_cache"].clear()
    p_mut = miner_mod.forecast_high_vol(
        "BTCUSDT", hour_start, now_ts=hour_start - 60, fetcher=make_fetcher(mutated_bars)
    )
    assert p_clean == p_mut
    assert len(miner_mod.STATE["model_cache"]["BTCUSDT"]["weights"]) == 9


def test_ohlcv_9feat_training_and_live_parity():
    """All 9 features in fit_ohlcv_logreg training must match live forecast features at
    info_cutoff_ts to 1e-12, with hod_rate and is_weekend aligned to target hour_start_ts."""
    import math
    from datetime import datetime, timezone
    from neurons import miner as miner_mod
    from template.scoring import HORIZON_GAP_HOURS, info_cutoff_ts

    # Start 200h before Saturday 2026-12-26 00:00:00 UTC so target index t=199 is Saturday 00:00 UTC
    # while cutoff_ts is Friday 23:00 UTC!
    sat_midnight = 1798243200
    assert datetime.fromtimestamp(sat_midnight, tz=timezone.utc).weekday() == 5  # Saturday
    assert datetime.fromtimestamp(sat_midnight - 3600, tz=timezone.utc).weekday() == 4  # Friday

    gap = HORIZON_GAP_HOURS
    t = 199  # target return index in rets; target candle is bars[t + 1] with open_ts = sat_midnight
    start_ts = sat_midnight - (t + 1) * 3600

    bars = []
    price = 100.0
    for k in range(230):
        open_ts = start_ts + k * 3600
        # Make every Saturday-midnight UTC hour (open_ts % 86400 == 0) high-volatility
        is_target_hod = (open_ts % 86400) == 0
        ret = 0.04 if is_target_hod else 0.001 + 0.0002 * (k % 5)
        nxt = price * math.exp(ret)
        high = max(price, nxt) * (1.0 + (0.02 if is_target_hod else 0.002 + 0.0003 * (k % 4)))
        low = min(price, nxt) * (1.0 - (0.015 if is_target_hod else 0.002))
        vol = 500.0 if is_target_hod else 100.0 + 10.0 * (k % 9)
        bars.append((open_ts, price, high, low, nxt, vol))
        price = nxt

    assert bars[t + 1][0] == sat_midnight

    # Training features for target t (exact logic used inside fit_ohlcv_logreg)
    ts, rets, ranges, vols = miner_mod._ohlcv_to_series(bars)
    c0 = t - VOL_LOOKBACK_HOURS - gap
    c1 = t - gap
    train_feats = miner_mod.extract_ohlcv_features(
        rets[c0:c1], ranges[c0:c1], vols[c0:c1], target_ts=ts[t + 1], lookback=VOL_LOOKBACK_HOURS, horizon_gap=gap
    )

    # Live features fetched strictly before cutoff_ts = info_cutoff_ts(sat_midnight, gap)
    cutoff = info_cutoff_ts(sat_midnight, gap)
    live_bars = [b for b in bars if b[0] + 3600 <= cutoff]
    _, l_rets, l_ranges, l_vols = miner_mod._ohlcv_to_series(live_bars)
    live_feats = miner_mod.extract_ohlcv_features(
        l_rets, l_ranges, l_vols, target_ts=sat_midnight, lookback=VOL_LOOKBACK_HOURS, horizon_gap=gap
    )

    assert len(train_feats) == len(live_feats) == 9
    for a, b in zip(train_feats, live_feats):
        assert a == pytest.approx(b, abs=1e-12)

    # Index 7: hod_rate - 0.5 must reflect all 7 high-vol hits at 00:00 UTC -> (7+1)/(7+2) - 0.5
    assert live_feats[7] == pytest.approx((7.0 + 1.0) / (7.0 + 2.0) - 0.5, abs=1e-9)
    # Index 8: is_weekend - 0.2857 must reflect Saturday (target_ts), NOT Friday (cutoff_ts)!
    assert live_feats[8] == pytest.approx(1.0 - 0.2857, abs=1e-9)


def test_miner_source_fallback_order_binance_coinbase_kraken(monkeypatch):
    """Miner candle fetcher must try Binance first, then Coinbase, then Kraken."""
    from neurons import miner as miner_mod

    dummy_bars = [(1798000000 + i * 3600, 100.0, 101.0, 99.0, 100.5, 10.0) for i in range(VOL_LOOKBACK_HOURS + 5)]
    calls = []

    def fail_binance(asset, before_ts, limit):
        calls.append("binance")
        raise RuntimeError("451 Client Error")

    def ok_coinbase(asset, before_ts, limit):
        calls.append("coinbase")
        return dummy_bars

    def ok_kraken(asset, before_ts, limit):
        calls.append("kraken")
        return dummy_bars

    monkeypatch.setattr(miner_mod, "_fetch_binance_ohlcv", fail_binance)
    monkeypatch.setattr(miner_mod, "_fetch_coinbase_ohlcv", ok_coinbase)
    monkeypatch.setattr(miner_mod, "_fetch_kraken_ohlcv", ok_kraken)

    bars, src = miner_mod.fetch_closed_hourly_ohlcv_with_source("BTCUSDT", 1798500000, limit=1000)
    assert src == "coinbase"
    assert len(bars) == len(dummy_bars)
    assert calls == ["binance", "coinbase"]

    # If Coinbase also fails, must fall back to Kraken third
    calls.clear()

    def fail_coinbase(asset, before_ts, limit):
        calls.append("coinbase")
        raise RuntimeError("coinbase timeout")

    monkeypatch.setattr(miner_mod, "_fetch_coinbase_ohlcv", fail_coinbase)
    bars2, src2 = miner_mod.fetch_closed_hourly_ohlcv_with_source("BTCUSDT", 1798500000, limit=1000)
    assert src2 == "kraken"
    assert len(bars2) == len(dummy_bars)
    assert calls == ["binance", "coinbase", "kraken"]


def test_miner_allowlist_requires_explicit_trust_and_validator_permit(monkeypatch):
    from neurons import miner as miner_mod

    configured = []
    monkeypatch.setattr(miner_mod, "STATE", {"hotkey_ss58": "miner", "allowed_hotkeys": set(), "model_cache": {}})
    monkeypatch.setattr(
        miner_mod.bt.http_auth,
        "configure_verifier",
        lambda hotkey, **kwargs: configured.append((hotkey, kwargs["trusted_sender_schemes"])),
    )

    trusted = "hk_trusted_validator"
    allowed = miner_mod._update_validator_allowlist(
        {
            "hotkeys": [trusted, "hk_unlisted_validator", "hk_revoked_validator"],
            "validator_permit": [True, True, False],
        },
        {trusted},
    )

    assert allowed == {trusted}
    assert miner_mod.STATE["allowed_hotkeys"] == {trusted}
    assert configured == [("miner", {trusted: bt.CRYPTO_SR25519})]

    revoked = miner_mod._update_validator_allowlist(
        {"hotkeys": [trusted], "validator_permit": [False]},
        {trusted},
    )
    assert revoked == set()
    assert miner_mod.STATE["allowed_hotkeys"] == set()


def test_failed_metagraph_refresh_keeps_allowlist_and_retries_with_new_connection(monkeypatch, caplog):
    from neurons import miner as miner_mod

    trusted = "hk_trusted_validator"
    monkeypatch.setattr(
        miner_mod,
        "STATE",
        {"hotkey_ss58": "miner", "allowed_hotkeys": {trusted}, "model_cache": {}},
    )
    monkeypatch.setattr(miner_mod.bt.http_auth, "configure_verifier", lambda *args, **kwargs: None)
    connections = []

    class FailedSubtensor:
        def close(self):
            self.closed = True

        def read(self, name, **kwargs):
            raise RuntimeError("temporary metagraph read failure")

    class RecoveredSubtensor:
        def close(self):
            self.closed = True

        def read(self, name, **kwargs):
            return {"hotkeys": [trusted], "validator_permit": [True]}

    def make_subtensor(network):
        connection = FailedSubtensor() if not connections else RecoveredSubtensor()
        connections.append(connection)
        return connection

    monkeypatch.setattr(miner_mod.bt, "Subtensor", make_subtensor)
    caplog.set_level(logging.WARNING, logger="miner")

    assert miner_mod._refresh_metagraph_allowlist("test", 794, {trusted}) is None
    assert miner_mod.STATE["allowed_hotkeys"] == {trusted}
    assert any("metagraph refresh failed" in record.getMessage() for record in caplog.records)

    assert miner_mod._refresh_metagraph_allowlist("test", 794, {trusted}) == {trusted}
    assert len(connections) == 2
    assert connections[0] is not connections[1]
    assert all(connection.closed for connection in connections)


def test_successful_metagraph_refresh_removes_validator_without_permit(monkeypatch):
    from neurons import miner as miner_mod

    trusted = "hk_trusted_validator"
    monkeypatch.setattr(
        miner_mod,
        "STATE",
        {"hotkey_ss58": "miner", "allowed_hotkeys": {trusted}, "model_cache": {}},
    )
    monkeypatch.setattr(miner_mod.bt.http_auth, "configure_verifier", lambda *args, **kwargs: None)

    class SubtensorWithoutPermit:
        def close(self):
            self.closed = True

        def read(self, name, **kwargs):
            return {"hotkeys": [trusted], "validator_permit": [False]}

    connection = SubtensorWithoutPermit()
    monkeypatch.setattr(miner_mod.bt, "Subtensor", lambda network: connection)

    assert miner_mod._refresh_metagraph_allowlist("test", 794, {trusted}) == set()
    assert miner_mod.STATE["allowed_hotkeys"] == set()
    assert connection.closed


def test_miner_refuses_authenticated_non_validator_caller(monkeypatch):
    from fastapi.testclient import TestClient
    from neurons import miner as miner_mod

    trusted_permitted = "hk_trusted_permitted"
    monkeypatch.setattr(
        miner_mod,
        "STATE",
        {"hotkey_ss58": "miner", "allowed_hotkeys": {trusted_permitted}, "model_cache": {}},
    )
    monkeypatch.setattr(
        miner_mod.bt.http_auth,
        "verify",
        lambda *args, **kwargs: SimpleNamespace(hotkey_ss58="hk_unlisted"),
    )
    forecast_calls = []
    monkeypatch.setattr(miner_mod, "forecast_high_vol", lambda *args: forecast_calls.append(args))
    client = TestClient(miner_mod.app)

    response = client.post(
        "/predict",
        json={
            "asset": "BTCUSDT",
            "hour_start_ts": 1800000000,
            "resolve_at": 1800003600,
            "request_id": "untrusted-request",
        },
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "Caller is not a trusted validator with validator_permit"
    assert forecast_calls == []


def _make_forward_validator(tmp_path, hotkeys=("hk_owner", "hk_fast", "hk_slow")):
    """Minimal validator instance wired for forward()/query tests with no network."""
    v = PredictionValidator.__new__(PredictionValidator)
    v.wallet = SimpleNamespace(hotkey=SimpleNamespace(ss58_address="hk_owner"))
    v.netuid = 794
    v.network = "test"
    v.state_file = str(tmp_path / "state.json")
    v.rounds_log = str(tmp_path / "public_rounds.jsonl")
    v.rolling_score = {hk: 0.0 for hk in hotkeys}
    v.rolling_score_05 = {hk: 0.0 for hk in hotkeys}
    v.last_round_hour = {}
    v.pending = {}
    v.asset_idx = 0
    v.miner_url = None
    v.miner_urls = {hk: f"http://127.0.0.1:9{idx}" for idx, hk in enumerate(hotkeys) if hk != "hk_owner"}
    fake_mg = {
        "owner_hotkey": "hk_owner",
        "hotkeys": list(hotkeys),
        "axons": [{"ip": 0, "port": 0}] * len(hotkeys),
    }
    v.subtensor = SimpleNamespace(read=lambda name, **kw: fake_mg)
    return v


def test_slow_miner_is_dropped_after_hard_total_timeout(monkeypatch, tmp_path, caplog):
    """A hanging miner must not block the round: it is cut off by the hard total
    timeout and counted as missing while fast miners are still accepted."""
    v = _make_forward_validator(tmp_path)
    monkeypatch.setattr(val_mod, "QUERY_TOTAL_TIMEOUT", 0.2)
    caplog.set_level(logging.WARNING, logger="validator")

    async def fake_sleep(_s):
        return None

    async def fake_query(client, url, miner_hk, body):
        req_id = json.loads(body.decode("utf-8"))["request_id"]
        if miner_hk == "hk_slow":
            await asyncio.Event().wait()  # hangs far longer than the timeout
        return {"request_id": req_id, "prob_high_vol": 0.61}

    monkeypatch.setattr(val_mod.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(v, "_query_miner", fake_query)
    monkeypatch.setattr(val_mod, "get_cutoff_baseline_prob", lambda *a, **k: 0.55)

    started = time.monotonic()
    asyncio.run(v.forward())
    elapsed = time.monotonic() - started

    assert elapsed < 2.0
    rd = next(iter(v.pending.values()))
    assert rd["preds"] == {"hk_fast": 0.61}
    assert "hk_slow" not in rd["preds"]
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert any(
        "uid=2 hk=hk_slow" in msg and "skipped" in msg and "timeout" in msg
        for msg in warnings
    ), warnings


def test_non_object_miner_response_is_missing_without_aborting_round(monkeypatch, tmp_path):
    v = _make_forward_validator(tmp_path)
    monkeypatch.setattr(val_mod, "QUERY_TOTAL_TIMEOUT", 0.2)

    async def fake_query(client, url, miner_hk, body):
        if miner_hk == "hk_fast":
            return [1, 2, 3]
        return {"request_id": json.loads(body.decode("utf-8"))["request_id"], "prob_high_vol": 0.61}

    monkeypatch.setattr(v, "_query_miner", fake_query)
    preds = asyncio.run(v._query_miners(
        [
            {"hotkey": "hk_owner", "axon": None},
            {"hotkey": "hk_fast", "axon": None},
            {"hotkey": "hk_slow", "axon": None},
        ],
        b'{"request_id":"rid"}',
        "rid",
        time.time() + 60,
    ))

    assert preds == {"hk_slow": 0.61}


def test_late_answer_after_hour_start_is_discarded_and_never_queried(monkeypatch, tmp_path):
    """An answer that arrives at/after hour_start counts as missing, and once
    hour_start has passed the validator does not query miners at all."""
    v = _make_forward_validator(tmp_path, hotkeys=("hk_owner", "hk_fast"))
    clock = {"t": 1000.0}
    hour_start = 2000.0
    calls = []

    async def fake_sleep(_s):
        return None

    async def fake_query(client, url, miner_hk, body):
        req_id = json.loads(body.decode("utf-8"))["request_id"]
        calls.append(miner_hk)
        clock["t"] = hour_start + 1.0  # answer arrives after hour_start
        return {"request_id": req_id, "prob_high_vol": 0.77}

    monkeypatch.setattr(val_mod.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(val_mod, "next_full_hour_ts", lambda now: int(hour_start))
    monkeypatch.setattr(val_mod.time, "time", lambda: clock["t"])
    monkeypatch.setattr(v, "_query_miner", fake_query)
    monkeypatch.setattr(val_mod, "get_cutoff_baseline_prob", lambda *a, **k: 0.55)

    asyncio.run(v.forward())
    rd = next(iter(v.pending.values()))
    assert rd["preds"] == {}
    assert calls == ["hk_fast"]

    preds = asyncio.run(v._query_miners([{"hotkey": "hk_fast", "axon": None}], b"{}", "rid", hour_start))
    assert preds == {}
    assert calls == ["hk_fast"]


def test_skipped_miner_exception_is_logged_as_warning_with_error(monkeypatch, tmp_path, caplog):
    """A miner whose query raises must be skipped with a WARNING naming its UID/hotkey
    and the exception type/message, while healthy miners still answer."""
    v = _make_forward_validator(tmp_path, hotkeys=("hk_owner", "hk_fast", "hk_bad"))
    caplog.set_level(logging.WARNING, logger="validator")

    async def fake_query(client, url, miner_hk, body):
        req_id = json.loads(body.decode("utf-8"))["request_id"]
        if miner_hk == "hk_bad":
            raise ConnectionError("connection refused by 127.0.0.1:92")
        return {"request_id": req_id, "prob_high_vol": 0.61}

    monkeypatch.setattr(v, "_query_miner", fake_query)
    neurons = [
        {"uid": 0, "hotkey": "hk_owner", "axon": None},
        {"uid": 1, "hotkey": "hk_fast", "axon": None},
        {"uid": 3, "hotkey": "hk_bad", "axon": None},
    ]
    preds = asyncio.run(v._query_miners(neurons, b'{"request_id":"rid"}', "rid", time.time() + 60))

    assert preds == {"hk_fast": 0.61}
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert any(
        "uid=3 hk=hk_bad" in msg
        and "skipped" in msg
        and "ConnectionError" in msg
        and "connection refused by 127.0.0.1:92" in msg
        for msg in warnings
    ), warnings


def test_skipped_miner_warnings_cover_missing_url_invalid_prob_and_bad_response(monkeypatch, tmp_path, caplog):
    """Every skipped-miner path logs a WARNING naming the miner and the reason."""
    v = _make_forward_validator(
        tmp_path,
        hotkeys=("hk_owner", "hk_nourl", "hk_badp", "hk_mism", "hk_arr", "hk_ok"),
    )
    v.miner_urls.pop("hk_nourl", None)
    caplog.set_level(logging.WARNING, logger="validator")

    async def fake_query(client, url, miner_hk, body):
        req_id = json.loads(body.decode("utf-8"))["request_id"]
        if miner_hk == "hk_badp":
            return {"request_id": req_id, "prob_high_vol": 1.5}
        if miner_hk == "hk_mism":
            return {"request_id": "wrong", "prob_high_vol": 0.5}
        if miner_hk == "hk_arr":
            return ["not", "an", "object"]
        return {"request_id": req_id, "prob_high_vol": 0.61}

    monkeypatch.setattr(v, "_query_miner", fake_query)
    neurons = [
        {"uid": 0, "hotkey": "hk_owner", "axon": None},
        {"uid": 1, "hotkey": "hk_nourl", "axon": None},
        {"uid": 2, "hotkey": "hk_badp", "axon": None},
        {"uid": 3, "hotkey": "hk_mism", "axon": None},
        {"uid": 4, "hotkey": "hk_arr", "axon": None},
        {"uid": 5, "hotkey": "hk_ok", "axon": None},
    ]
    preds = asyncio.run(v._query_miners(neurons, b'{"request_id":"rid"}', "rid", time.time() + 60))

    assert preds == {"hk_ok": 0.61}
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert any(
        "uid=1 hk=hk_nourl" in msg and "no axon URL configured" in msg
        for msg in warnings
    ), warnings
    assert any(
        "uid=2 hk=hk_badp" in msg
        and "invalid probability" in msg
        and "ValueError" in msg
        and "Invalid probability: 1.5" in msg
        for msg in warnings
    ), warnings
    assert any(
        "uid=3 hk=hk_mism" in msg
        and "mismatched request_id" in msg
        and "'wrong' != 'rid'" in msg
        for msg in warnings
    ), warnings
    assert any(
        "uid=4 hk=hk_arr" in msg and "non-object response" in msg and "list" in msg
        for msg in warnings
    ), warnings


def test_missing_prediction_at_resolution_is_logged_as_warning(monkeypatch, tmp_path, caplog):
    """A skipped miner is counted as missing (score 0.0) at resolution with a
    WARNING naming its UID/hotkey, round and asset; the owner is not warned."""
    v = _make_forward_validator(tmp_path, hotkeys=("hk_owner", "hk_fast", "hk_slow"))
    now = time.time()
    due_hour = int(now // 3600 * 3600) - 3600
    v.pending = {
        "due-round": {
            "asset": "ETHUSDT",
            "hour_start_ts": due_hour,
            "resolve_at": due_hour + 3600,
            "preds": {"hk_fast": 0.70},
            "active_hks": ["hk_owner", "hk_fast", "hk_slow"],
            "miner_uids": {"hk_owner": 0, "hk_fast": 1, "hk_slow": 2},
        }
    }
    past_169 = [0.01] * (VOL_LOOKBACK_HOURS + 1)
    caplog.set_level(logging.WARNING, logger="validator")

    def fake_oracle(asset, hour_start, exchanges=("binance", "coinbase", "kraken"), horizon_gap=0):
        return 0.02, past_169, ("binance",)

    monkeypatch.setattr(val_mod, "get_hourly_volatility_series", fake_oracle)
    monkeypatch.setattr(bt, "set_weights", lambda **kwargs: "ok")

    asyncio.run(v._resolve_and_score())

    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert any(
        "uid=2 hk=hk_slow" in msg
        and "missing prediction" in msg
        and "due-roun" in msg
        and "ETHUSDT" in msg
        and "score=0.0" in msg
        for msg in warnings
    ), warnings
    assert not any("hk_owner" in msg and "missing prediction" in msg for msg in warnings), warnings


def test_forward_resolves_due_rounds_before_issuing_new_round(monkeypatch, tmp_path):
    """A due pending round must be scored and logged before the next round is issued."""
    v = _make_forward_validator(tmp_path, hotkeys=("hk_owner", "hk_fast"))
    now = time.time()
    due_hour = int(now // 3600 * 3600) - 3600
    v.pending = {
        "due-round": {
            "asset": "ETHUSDT",
            "hour_start_ts": due_hour,
            "resolve_at": due_hour + 3600,
            "preds": {"hk_fast": 0.70},
            "active_hks": ["hk_owner", "hk_fast"],
        }
    }
    past_169 = [0.01] * (VOL_LOOKBACK_HOURS + 1)

    def fake_oracle(asset, hour_start, exchanges=("binance", "coinbase", "kraken"), horizon_gap=0):
        return 0.02, past_169, ("binance",)

    async def fake_sleep(_s):
        return None

    async def fake_query(client, url, miner_hk, body):
        # By the time the new round is queried, the due round must already be resolved.
        assert "due-round" not in v.pending
        assert len(report_mod.load_rounds(v.rounds_log)) == 1
        req_id = json.loads(body.decode("utf-8"))["request_id"]
        return {"request_id": req_id, "prob_high_vol": 0.60}

    monkeypatch.setattr(val_mod.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(val_mod, "get_hourly_volatility_series", fake_oracle)
    monkeypatch.setattr(val_mod, "get_cutoff_baseline_prob", lambda *a, **k: 0.55)
    monkeypatch.setattr(v, "_query_miner", fake_query)
    monkeypatch.setattr(bt, "set_weights", lambda **kwargs: "ok")

    asyncio.run(v.forward())

    assert "due-round" not in v.pending
    assert len(v.pending) == 1
    assert len(report_mod.load_rounds(v.rounds_log)) == 1


def test_late_round_scores_from_own_hour_candles_within_24h(monkeypatch, tmp_path):
    """A round resolved hours after its hour still scores from the candles of its
    own hour (not the current hour), instead of expiring after 60s."""
    from template.scoring import HORIZON_GAP_HOURS

    v = _make_forward_validator(tmp_path, hotkeys=("hk_owner", "hk_fast"))
    now = time.time()
    late_hour = int(now // 3600 * 3600) - 5 * 3600  # resolve_at was ~4h ago
    v.pending = {
        "late-round": {
            "asset": "BTCUSDT",
            "hour_start_ts": late_hour,
            "resolve_at": late_hour + 3600,
            "preds": {"hk_fast": 0.70},
            "active_hks": ["hk_owner", "hk_fast"],
        }
    }
    past_169 = [0.01] * (VOL_LOOKBACK_HOURS + 1)
    seen = []

    def fake_oracle(asset, hour_start, exchanges=("binance", "coinbase", "kraken"), horizon_gap=0):
        seen.append((asset, hour_start, horizon_gap))
        return 0.02, past_169, ("binance",)

    monkeypatch.setattr(val_mod, "get_hourly_volatility_series", fake_oracle)
    monkeypatch.setattr(bt, "set_weights", lambda **kwargs: "ok")

    asyncio.run(v._resolve_and_score())

    assert seen == [("BTCUSDT", late_hour, HORIZON_GAP_HOURS)]
    assert v.pending == {}
    rec = report_mod.load_rounds(v.rounds_log)[0]
    assert rec["hour_start_ts"] == late_hour
    assert rec["outcome"] is True
    assert rec["scores"]["hk_fast"] == pytest.approx(
        round(brier_skill_score(0.70, True, baseline_prob=rec["baseline_prob"]), 6), abs=1e-5
    )


def test_late_round_stays_pending_without_data_and_expires_after_24h(monkeypatch, tmp_path):
    """Rounds with unavailable candle data stay pending; rounds >24h past
    resolve_at are dropped without scoring."""
    v = _make_forward_validator(tmp_path, hotkeys=("hk_owner", "hk_fast"))
    now = time.time()
    fresh_hour = int(now // 3600 * 3600) - 3 * 3600
    stale_hour = int(now // 3600 * 3600) - 30 * 3600
    v.pending = {
        "no-data": {
            "asset": "BTCUSDT",
            "hour_start_ts": fresh_hour,
            "resolve_at": fresh_hour + 3600,
            "preds": {"hk_fast": 0.60},
            "active_hks": ["hk_owner", "hk_fast"],
        },
        "too-old": {
            "asset": "ETHUSDT",
            "hour_start_ts": stale_hour,
            "resolve_at": stale_hour + 3600,
            "preds": {"hk_fast": 0.60},
            "active_hks": ["hk_owner", "hk_fast"],
        },
    }

    def failing_oracle(*a, **k):
        raise RuntimeError("candles unavailable")

    monkeypatch.setattr(val_mod, "get_hourly_volatility_series", failing_oracle)
    monkeypatch.setattr(bt, "set_weights", lambda **kwargs: "ok")

    asyncio.run(v._resolve_and_score())

    assert "no-data" in v.pending
    assert "too-old" not in v.pending
    assert not os.path.exists(v.rounds_log)


def test_query_miner_rejects_oversized_response(monkeypatch, tmp_path):
    """_query_miner must refuse responses above MAX_RESPONSE_BYTES."""
    v = _make_forward_validator(tmp_path, hotkeys=("hk_owner", "hk_fast"))
    monkeypatch.setattr(val_mod, "MAX_RESPONSE_BYTES", 256)
    monkeypatch.setattr(bt.http_auth, "sign", lambda *a, **k: {})

    def handler(request):
        return httpx.Response(200, json={"request_id": "r", "prob_high_vol": 0.6, "pad": "x" * 2000})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await v._query_miner(client, "http://miner", "hk_fast", b"{}")

    with pytest.raises(ValueError):
        asyncio.run(run())

    def small_handler(request):
        return httpx.Response(200, json={"request_id": "r", "prob_high_vol": 0.6})

    async def run_small():
        async with httpx.AsyncClient(transport=httpx.MockTransport(small_handler)) as client:
            return await v._query_miner(client, "http://miner", "hk_fast", b"{}")

    assert asyncio.run(run_small())["prob_high_vol"] == 0.6


def test_query_miner_requests_identity_and_rejects_encoded_response(monkeypatch, tmp_path):
    v = _make_forward_validator(tmp_path, hotkeys=("hk_owner", "hk_fast"))
    monkeypatch.setattr(bt.http_auth, "sign", lambda *a, **k: {})
    received_headers = {}

    def compressed_handler(request):
        received_headers.update(request.headers)
        return httpx.Response(200, headers={"Content-Encoding": "gzip"}, stream=httpx.ByteStream(b"compressed"))

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(compressed_handler)) as client:
            return await v._query_miner(client, "http://miner", "hk_fast", b"{}")

    with pytest.raises(ValueError, match="unexpected Content-Encoding: gzip"):
        asyncio.run(run())
    assert received_headers["accept-encoding"] == "identity"


def test_validator_miner_http_client_has_no_connection_limit():
    assert val_mod.MINER_HTTP_LIMITS.max_connections is None
    assert val_mod.MINER_HTTP_LIMITS.max_keepalive_connections is None
