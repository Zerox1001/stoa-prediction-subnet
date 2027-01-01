"""
miner.py — Hourly Volatility-Regime Prediction Subnet (Bittensor v11)

FastAPI HTTP miner returning calibrated `prob_high_vol` in [0.0, 1.0] using a
strictly causal logistic regression model fit on historical hourly closes.
Incoming POST /predict requests are authenticated with `bt.http_auth.verify`.
"""

import argparse
import logging
import math
import os
import statistics
import threading
import time
from datetime import datetime, timezone
import numpy as np
import requests
import uvicorn
import bittensor as bt
from fastapi import FastAPI, HTTPException, Request

from template.protocol import PredictionRequest, PredictionResponse
from template.scoring import (
    HORIZON_GAP_HOURS,
    VOL_LOOKBACK_HOURS,
    compute_abs_log_returns,
    fit_vol_logreg,
    info_cutoff_ts,
    predict_vol_prob,
    volatility_label,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("miner")

app = FastAPI(title="Volatility-Regime Prediction Miner (Bittensor v11)")
nonce_store = bt.http_auth.InMemoryNonceStore(retention=60.0)

REFIT_INTERVAL_SECONDS = 24 * 3600
TRAIN_BARS = 1000

STATE = {
    "hotkey_ss58": None,
    "allowed_hotkeys": set(),
    "model_cache": {},  # asset -> {"weights": [...], "fitted_at": ts}
}


def _authorized_validator_hotkeys(metagraph: dict, trusted_validators: set[str]) -> set[str]:
    """Return explicitly trusted hotkeys that currently hold validator permits."""
    try:
        hotkeys = list(metagraph["hotkeys"])
        permits = list(metagraph["validator_permit"])
    except (KeyError, TypeError):
        log.warning("metagraph lacks validator permit data; refusing all callers")
        return set()

    if len(hotkeys) != len(permits):
        log.warning("metagraph hotkey/validator permit lengths differ; refusing all callers")
        return set()

    return {
        hotkey
        for hotkey, has_permit in zip(hotkeys, permits)
        if isinstance(hotkey, str) and hotkey in trusted_validators and bool(has_permit)
    }


def _update_validator_allowlist(metagraph: dict, trusted_validators: set[str]) -> set[str]:
    allowed = _authorized_validator_hotkeys(metagraph, trusted_validators)
    STATE["allowed_hotkeys"] = allowed
    if allowed and STATE["hotkey_ss58"]:
        schemes = {hotkey: bt.CRYPTO_SR25519 for hotkey in allowed}
        bt.http_auth.configure_verifier(STATE["hotkey_ss58"], trusted_sender_schemes=schemes)
    return allowed


KRAKEN_PAIRS = {"BTCUSDT": "XBTUSD", "ETHUSDT": "ETHUSD", "SOLUSDT": "SOLUSD"}
COINBASE_PAIRS = {"BTCUSDT": "BTC-USD", "ETHUSDT": "ETH-USD", "SOLUSDT": "SOL-USD"}


def _fetch_binance_ohlcv(asset: str, before_ts: float, limit: int) -> list[tuple[int, float, float, float, float, float]]:
    """Return chronological (open_ts_sec, open, high, low, close, volume) closed strictly before before_ts."""
    end_ms = int(before_ts * 1000) - 1
    r = requests.get(
        "https://api.binance.com/api/v3/klines",
        params={"symbol": asset, "interval": "1h", "endTime": end_ms, "limit": limit},
        timeout=10,
    )
    r.raise_for_status()
    klines = r.json()
    cutoff_ms = int(before_ts * 1000)
    return [
        (int(k[0]) // 1000, float(k[1]), float(k[2]), float(k[3]), float(k[4]), float(k[5]))
        for k in klines
        if int(k[6]) < cutoff_ms
    ]


def _fetch_kraken_ohlcv(asset: str, before_ts: float, limit: int) -> list[tuple[int, float, float, float, float, float]]:
    pair = KRAKEN_PAIRS[asset]
    since = int(before_ts) - max(limit, 200) * 3600
    r = requests.get(
        "https://api.kraken.com/0/public/OHLC",
        params={"pair": pair, "interval": 60, "since": since},
        timeout=10,
    )
    r.raise_for_status()
    data = r.json()
    if data.get("error"):
        raise RuntimeError(f"Kraken error: {data['error']}")
    result = data["result"]
    candles = next(v for k, v in result.items() if k != "last")
    # Kraken OHLC row: [time_sec, open, high, low, close, vwap, volume, count]
    rows = [
        (int(c[0]), float(c[1]), float(c[2]), float(c[3]), float(c[4]), float(c[6]))
        for c in candles
        if int(c[0]) + 3600 <= int(before_ts)
    ]
    return rows[-limit:]


def _fetch_coinbase_ohlcv(asset: str, before_ts: float, limit: int) -> list[tuple[int, float, float, float, float, float]]:
    pair = COINBASE_PAIRS[asset]
    rows: dict[int, tuple[int, float, float, float, float, float]] = {}
    end_ts = int(before_ts)
    pages = max(1, (limit + 299) // 300)
    for _ in range(min(pages, 4)):
        start_ts = end_ts - 300 * 3600
        r = requests.get(
            f"https://api.exchange.coinbase.com/products/{pair}/candles",
            params={"granularity": 3600, "start": start_ts, "end": end_ts},
            timeout=10,
        )
        r.raise_for_status()
        # Coinbase row: [time_sec, low, high, open, close, volume]
        for c in r.json():
            open_ts = int(c[0])
            if open_ts + 3600 <= int(before_ts):
                rows[open_ts] = (open_ts, float(c[3]), float(c[2]), float(c[1]), float(c[4]), float(c[5]))
        end_ts = start_ts
        if len(rows) >= limit:
            break
    ordered = [rows[t] for t in sorted(rows)]
    return ordered[-limit:]


def _fetch_binance_closes(asset: str, before_ts: float, limit: int) -> list[float]:
    return [b[4] for b in _fetch_binance_ohlcv(asset, before_ts, limit)]


def _fetch_kraken_closes(asset: str, before_ts: float, limit: int) -> list[float]:
    return [b[4] for b in _fetch_kraken_ohlcv(asset, before_ts, limit)]


def _fetch_coinbase_closes(asset: str, before_ts: float, limit: int) -> list[float]:
    return [b[4] for b in _fetch_coinbase_ohlcv(asset, before_ts, limit)]


def fetch_closed_hourly_ohlcv_with_source(
    asset: str,
    before_ts: float,
    limit: int = TRAIN_BARS,
) -> tuple[list[tuple[int, float, float, float, float, float]], str]:
    """
    Fetch closed 1h OHLCV bars strictly prior to `before_ts` (no future data).
    Tries Binance first, then Coinbase (full 1,000+ bar history from US IPs), then Kraken.
    Returns (bars, source_name).
    """
    last_err: Exception | None = None
    for name, fn in (
        ("binance", _fetch_binance_ohlcv),
        ("coinbase", _fetch_coinbase_ohlcv),
        ("kraken", _fetch_kraken_ohlcv),
    ):
        try:
            bars = fn(asset, before_ts, limit)
            if len(bars) >= VOL_LOOKBACK_HOURS + 1:
                return bars, name
            raise RuntimeError(f"{name} returned only {len(bars)} closed bars")
        except Exception as e:
            last_err = e
            log.warning("[miner] %s fetch failed for %s: %s", name, asset, e)
    raise RuntimeError(f"All candle sources failed for {asset}: {last_err}")


def fetch_closed_hourly_ohlcv(
    asset: str,
    before_ts: float,
    limit: int = TRAIN_BARS,
) -> list[tuple[int, float, float, float, float, float]]:
    """Fetch closed 1h OHLCV bars strictly prior to `before_ts`."""
    bars, _ = fetch_closed_hourly_ohlcv_with_source(asset, before_ts=before_ts, limit=limit)
    return bars


def fetch_closed_hourly_closes(asset: str, before_ts: float, limit: int = TRAIN_BARS) -> list[float]:
    """Fetch closed 1h close prices strictly prior to `before_ts`."""
    return [b[4] for b in fetch_closed_hourly_ohlcv(asset, before_ts=before_ts, limit=limit)]


def extract_ohlcv_features(
    rets_window: list[float],
    ranges_window: list[float],
    vols_window: list[float],
    target_ts: int,
    lookback: int = VOL_LOOKBACK_HOURS,
    horizon_gap: int = HORIZON_GAP_HOURS,
) -> list[float]:
    """
    Strictly causal 9-feature vector from `lookback` hourly bars ending at `info_cutoff_ts`:
      [1.0, log1p(r1), log1p(r6), log1p(r24), log1p(hl1), log1p(hl6), log1p(v1), hod_rate - 0.5, is_weekend - 0.2857]
    """
    if len(rets_window) < lookback or len(ranges_window) < lookback or len(vols_window) < lookback:
        raise ValueError(f"Need at least {lookback} past bars")
    r_win = rets_window[-lookback:]
    hl_win = ranges_window[-lookback:]
    v_win = vols_window[-lookback:]

    med_r = float(statistics.median(r_win))
    if med_r <= 0.0:
        return [1.0] + [0.0] * 8

    r1 = r_win[-1] / med_r
    r6 = (sum(r_win[-6:]) / 6.0) / med_r
    r24 = (sum(r_win[-24:]) / 24.0) / med_r

    med_hl = float(statistics.median(hl_win)) or 1e-6
    hl1 = hl_win[-1] / med_hl
    hl6 = (sum(hl_win[-6:]) / 6.0) / med_hl

    med_v = float(statistics.median(v_win)) or 1e-6
    v1 = v_win[-1] / med_v

    hod_offset = int(horizon_gap) % 24
    same_hod = r_win[hod_offset::24]
    hod_rate = (sum(1.0 for v in same_hod if v > med_r) + 1.0) / (len(same_hod) + 2.0)

    dt = datetime.fromtimestamp(int(target_ts), tz=timezone.utc)
    is_weekend = 1.0 if dt.weekday() >= 5 else 0.0

    return [
        1.0,
        math.log1p(r1),
        math.log1p(r6),
        math.log1p(r24),
        math.log1p(hl1),
        math.log1p(hl6),
        math.log1p(v1),
        hod_rate - 0.5,
        is_weekend - 0.2857,
    ]


def _ohlcv_to_series(
    bars: list[tuple[int, float, float, float, float, float]],
) -> tuple[list[int], list[float], list[float], list[float]]:
    ts = [int(b[0]) for b in bars]
    closes = [float(b[4]) for b in bars]
    rets = compute_abs_log_returns(closes)
    ranges = [abs(math.log(max(float(b[2]), 1e-9) / max(float(b[3]), 1e-9))) for b in bars[1:]]
    vols = [max(float(b[5]), 0.0) for b in bars[1:]]
    return ts, rets, ranges, vols


def fit_ohlcv_logreg(
    bars: list[tuple[int, float, float, float, float, float]],
    lookback: int = VOL_LOOKBACK_HOURS,
    horizon_gap: int = HORIZON_GAP_HOURS,
    lr: float = 0.15,
    steps: int = 200,
    l2: float = 0.01,
) -> list[float]:
    """Fit L2-regularized causal 9-feature OHLCV+weekend logistic regression for `horizon_gap`."""
    ts, rets, ranges, vols = _ohlcv_to_series(bars)
    gap = int(horizon_gap)
    X_rows = []
    y_rows = []
    for t in range(lookback + gap, len(rets)):
        lbl = volatility_label(rets[t], rets[t - lookback : t], lookback=lookback)
        if lbl is None:
            continue
        c0 = t - lookback - gap
        c1 = t - gap
        X_rows.append(extract_ohlcv_features(rets[c0:c1], ranges[c0:c1], vols[c0:c1], ts[t + 1], lookback, gap))
        y_rows.append(1.0 if lbl else 0.0)
    if len(X_rows) < 20:
        return [0.0] * 9
    X = np.array(X_rows, dtype=np.float64)
    y = np.array(y_rows, dtype=np.float64)
    w = np.zeros(X.shape[1], dtype=np.float64)
    reg = np.ones_like(w) * l2
    reg[0] = 0.0
    for _ in range(steps):
        z = np.clip(X @ w, -20.0, 20.0)
        p = 1.0 / (1.0 + np.exp(-z))
        w -= lr * ((X.T @ (p - y)) / len(y) + reg * w)
    return w.tolist()


def predict_ohlcv_prob(
    bars: list[tuple[int, float, float, float, float, float]],
    weights: list[float],
    target_ts: int,
    lookback: int = VOL_LOOKBACK_HOURS,
    horizon_gap: int = HORIZON_GAP_HOURS,
) -> float:
    """Predict calibrated P(high_vol) in [0.05, 0.95] from OHLCV bars strictly prior to cutoff."""
    _, rets, ranges, vols = _ohlcv_to_series(bars)
    feats = extract_ohlcv_features(rets, ranges, vols, target_ts=target_ts, lookback=lookback, horizon_gap=horizon_gap)
    z = max(-20.0, min(20.0, sum(f * wi for f, wi in zip(feats, weights))))
    return max(0.05, min(0.95, 1.0 / (1.0 + math.exp(-z))))


def forecast_high_vol(
    asset: str,
    hour_start_ts: float,
    now_ts: float | None = None,
    fetcher=None,
) -> float:
    """Strictly causal 9-feature OHLCV+weekend logistic-regression forecast for [hour_start_ts, hour_start_ts + 3600].

    Uses the single information cutoff `cutoff_ts = info_cutoff_ts(hour_start_ts)`
    (`hour_start_ts - 3600`), so the last known closed candle ends 1 hour before
    `hour_start_ts` — matching both training (`fit_ohlcv_logreg`) and validator baseline.
    """
    now = time.time() if now_ts is None else float(now_ts)
    causal_cutoff = min(now, float(info_cutoff_ts(hour_start_ts, HORIZON_GAP_HOURS)))
    fetch_fn = fetch_closed_hourly_ohlcv if fetcher is None else fetcher
    cache = STATE["model_cache"].get(asset)

    if cache is None or (now - cache["fitted_at"]) >= REFIT_INTERVAL_SECONDS:
        if fetcher is None:
            bars, source_name = fetch_closed_hourly_ohlcv_with_source(asset, before_ts=causal_cutoff, limit=TRAIN_BARS)
        else:
            bars = fetch_fn(asset, before_ts=causal_cutoff, limit=TRAIN_BARS)
            source_name = "custom"
        if bars and not isinstance(bars[0], (tuple, list)):
            # Backward-compatible fallback if a caller passes a closes-only fetcher
            weights = fit_vol_logreg(bars, lookback=VOL_LOOKBACK_HOURS, horizon_gap=HORIZON_GAP_HOURS)
            STATE["model_cache"][asset] = {"weights": weights, "fitted_at": now, "mode": "closes", "source": source_name, "train_bars": len(bars)}
        else:
            weights = fit_ohlcv_logreg(bars, lookback=VOL_LOOKBACK_HOURS, horizon_gap=HORIZON_GAP_HOURS)
            STATE["model_cache"][asset] = {"weights": weights, "fitted_at": now, "mode": "ohlcv", "source": source_name, "train_bars": len(bars)}
        log.info("[miner] trained %s model on source=%s bars=%d", asset, source_name, len(bars))
    else:
        bars = fetch_fn(asset, before_ts=causal_cutoff, limit=VOL_LOOKBACK_HOURS + 5)
        weights = cache["weights"]

    if not bars or len(bars) < VOL_LOOKBACK_HOURS + 1:
        return 0.50
    if not isinstance(bars[0], (tuple, list)):
        rets = compute_abs_log_returns(bars)
        return predict_vol_prob(rets, weights, lookback=VOL_LOOKBACK_HOURS, horizon_gap=HORIZON_GAP_HOURS)
    return predict_ohlcv_prob(
        bars,
        weights,
        target_ts=int(hour_start_ts),
        lookback=VOL_LOOKBACK_HOURS,
        horizon_gap=HORIZON_GAP_HOURS,
    )


@app.get("/health")
async def health():
    return {"status": "ok", "hotkey": STATE["hotkey_ss58"]}


@app.post("/predict", response_model=PredictionResponse)
async def predict(request: Request):
    body = await request.body()
    self_hk = STATE["hotkey_ss58"]
    if not self_hk:
        raise HTTPException(status_code=503, detail="Miner hotkey not initialized")

    try:
        caller = bt.http_auth.verify(
            request.headers,
            body,
            method="POST",
            path="/predict",
            self_hotkey_ss58=self_hk,
            nonce_store=nonce_store,
        )
    except bt.http_auth.AuthError as e:
        raise HTTPException(status_code=401, detail=f"Auth failed: {e}")

    if caller.hotkey_ss58 not in STATE["allowed_hotkeys"]:
        raise HTTPException(status_code=403, detail="Caller is not a trusted validator with validator_permit")

    try:
        req = PredictionRequest.model_validate_json(body)
    except Exception as e:
        raise HTTPException(status_code=422, detail=f"Invalid request payload: {e}")

    try:
        prob_high_vol = forecast_high_vol(req.asset, req.hour_start_ts)
    except Exception as e:
        log.warning("fallback to 0.50 due to error: %s", e)
        prob_high_vol = 0.50

    prob_high_vol = round(prob_high_vol, 4)
    log.info(
        "caller=%s asset=%s req=%s prob_high_vol=%.4f",
        caller.hotkey_ss58[:8],
        req.asset,
        req.request_id[:8],
        prob_high_vol,
    )
    return PredictionResponse(request_id=req.request_id, prob_high_vol=prob_high_vol)


def _start_metagraph_refresher(netuid: int, network: str, static_trusted: set[str], interval_s: int = 900):
    """Refresh the explicit trusted list against current on-chain validator permits."""
    def _loop():
        while True:
            time.sleep(interval_s)
            _refresh_metagraph_allowlist(network, netuid, static_trusted)

    t = threading.Thread(target=_loop, daemon=True)
    t.start()


def _refresh_metagraph_allowlist(network: str, netuid: int, static_trusted: set[str]) -> set[str] | None:
    """Refresh from a new chain connection, retaining the last good set on any failure."""
    previous_allowed = set(STATE["allowed_hotkeys"])
    subtensor = None
    try:
        subtensor = bt.Subtensor(network=network)
        metagraph = subtensor.read("metagraph", netuid=netuid)
        allowed = _update_validator_allowlist(metagraph, static_trusted)
        log.info("Refreshed validator allowlist (%d permitted trusted hotkeys)", len(allowed))
        return allowed
    except Exception as e:
        STATE["allowed_hotkeys"] = previous_allowed
        log.warning("metagraph refresh failed: %s", e)
        return None
    finally:
        if subtensor is not None:
            try:
                subtensor.close()
            except Exception as e:
                log.warning("failed to close subtensor connection: %s", e)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--wallet", default="owner")
    parser.add_argument("--hotkey", default="miner")
    parser.add_argument("--wallet-path", default=os.path.expanduser("~/.bittensor/wallets"))
    parser.add_argument("--netuid", type=int, required=True)
    parser.add_argument("--network", default="test")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8091)
    parser.add_argument("--external-ip", default=None, help="Public IP to publish via ServeAxon")
    parser.add_argument("--serve-axon", action="store_true", help="Publish ip:port on-chain with bt.ServeAxon")
    parser.add_argument("--trusted-validator", action="append", required=True, help="Trusted validator hotkey SS58 (sr25519)")
    args = parser.parse_args()

    wallet = bt.Wallet(name=args.wallet, hotkey=args.hotkey, path=args.wallet_path)
    STATE["hotkey_ss58"] = wallet.hotkey.ss58_address
    trusted_validators = set(args.trusted_validator)
    sub = bt.Subtensor(network=args.network)
    metagraph = sub.read("metagraph", netuid=args.netuid)
    allowed = _update_validator_allowlist(metagraph, trusted_validators)
    if not allowed:
        log.warning("No --trusted-validator hotkey currently has validator_permit on netuid=%d", args.netuid)

    if args.serve_axon and args.external_ip:
        res = sub.execute(
            bt.ServeAxon(netuid=args.netuid, ip=args.external_ip, port=args.port, protocol=4, version=1),
            wallet,
        )
        log.info("ServeAxon published %s:%d -> %s", args.external_ip, args.port, res)
    _start_metagraph_refresher(args.netuid, args.network, trusted_validators)

    log.info("Starting miner hotkey=%s on %s:%d (permitted trusted validators=%d)", STATE["hotkey_ss58"], args.host, args.port, len(allowed))
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
