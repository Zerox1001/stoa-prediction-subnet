"""
miner.py — Hourly Volatility-Regime Prediction Subnet (Bittensor v11)

FastAPI HTTP miner returning calibrated `prob_high_vol` in [0.0, 1.0] using a
strictly causal logistic regression model fit on historical hourly closes.
Incoming POST /predict requests are authenticated with `bt.http_auth.verify`.
"""

import argparse
import logging
import os
import threading
import time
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
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("miner")

app = FastAPI(title="Volatility-Regime Prediction Miner (Bittensor v11)")
nonce_store = bt.http_auth.InMemoryNonceStore(retention=60.0)

REFIT_INTERVAL_SECONDS = 24 * 3600
TRAIN_BARS = 1000

STATE = {
    "hotkey_ss58": None,
    "allow_unregistered": True,
    "allowed_hotkeys": set(),
    "model_cache": {},  # asset -> {"weights": [...], "fitted_at": ts}
}


KRAKEN_PAIRS = {"BTCUSDT": "XBTUSD", "ETHUSDT": "ETHUSD", "SOLUSDT": "SOLUSD"}
COINBASE_PAIRS = {"BTCUSDT": "BTC-USD", "ETHUSDT": "ETH-USD", "SOLUSDT": "SOL-USD"}


def _fetch_binance_closes(asset: str, before_ts: float, limit: int) -> list[float]:
    end_ms = int(before_ts * 1000) - 1
    r = requests.get(
        "https://api.binance.com/api/v3/klines",
        params={"symbol": asset, "interval": "1h", "endTime": end_ms, "limit": limit},
        timeout=10,
    )
    r.raise_for_status()
    klines = r.json()
    cutoff_ms = int(before_ts * 1000)
    return [float(k[4]) for k in klines if int(k[6]) < cutoff_ms]


def _fetch_kraken_closes(asset: str, before_ts: float, limit: int) -> list[float]:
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
    closes = [float(c[4]) for c in candles if int(c[0]) + 3600 <= int(before_ts)]
    return closes[-limit:]


def _fetch_coinbase_closes(asset: str, before_ts: float, limit: int) -> list[float]:
    pair = COINBASE_PAIRS[asset]
    rows: dict[int, float] = {}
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
        for c in r.json():
            open_ts = int(c[0])
            if open_ts + 3600 <= int(before_ts):
                rows[open_ts] = float(c[4])
        end_ts = start_ts
        if len(rows) >= limit:
            break
    ordered = [rows[t] for t in sorted(rows)]
    return ordered[-limit:]


def fetch_closed_hourly_closes(asset: str, before_ts: float, limit: int = TRAIN_BARS) -> list[float]:
    """
    Fetch closed 1h candles strictly prior to `before_ts` (no future data).
    Tries Binance first, then falls back to Kraken and Coinbase (works from US IPs).
    """
    last_err: Exception | None = None
    for name, fn in (
        ("binance", _fetch_binance_closes),
        ("kraken", _fetch_kraken_closes),
        ("coinbase", _fetch_coinbase_closes),
    ):
        try:
            closes = fn(asset, before_ts, limit)
            if len(closes) >= VOL_LOOKBACK_HOURS + 1:
                return closes
            raise RuntimeError(f"{name} returned only {len(closes)} closed bars")
        except Exception as e:
            last_err = e
            log.warning("[miner] %s fetch failed for %s: %s", name, asset, e)
    raise RuntimeError(f"All candle sources failed for {asset}: {last_err}")


def forecast_high_vol(
    asset: str,
    hour_start_ts: float,
    now_ts: float | None = None,
    fetcher=None,
) -> float:
    """Strictly causal logistic-regression forecast for [hour_start_ts, hour_start_ts + 3600].

    Uses the single information cutoff `cutoff_ts = info_cutoff_ts(hour_start_ts)`
    (`hour_start_ts - 3600`), so the last known closed candle ends 1 hour before
    `hour_start_ts` — matching both training (`fit_vol_logreg`) and validator baseline.
    """
    now = time.time() if now_ts is None else float(now_ts)
    causal_cutoff = min(now, float(info_cutoff_ts(hour_start_ts, HORIZON_GAP_HOURS)))
    fetch_fn = fetch_closed_hourly_closes if fetcher is None else fetcher
    cache = STATE["model_cache"].get(asset)

    if cache is None or (now - cache["fitted_at"]) >= REFIT_INTERVAL_SECONDS:
        closes = fetch_fn(asset, before_ts=causal_cutoff, limit=TRAIN_BARS)
        weights = fit_vol_logreg(closes, lookback=VOL_LOOKBACK_HOURS, horizon_gap=HORIZON_GAP_HOURS)
        STATE["model_cache"][asset] = {"weights": weights, "fitted_at": now}
    else:
        closes = fetch_fn(asset, before_ts=causal_cutoff, limit=VOL_LOOKBACK_HOURS + 5)
        weights = cache["weights"]

    rets = compute_abs_log_returns(closes)
    if len(rets) < VOL_LOOKBACK_HOURS:
        return 0.50
    return predict_vol_prob(rets, weights, lookback=VOL_LOOKBACK_HOURS, horizon_gap=HORIZON_GAP_HOURS)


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

    if not STATE["allow_unregistered"] and caller.hotkey_ss58 not in STATE["allowed_hotkeys"]:
        raise HTTPException(status_code=403, detail="Caller hotkey not in metagraph")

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


def _start_metagraph_refresher(netuid: int, network: str, static_trusted: list[str], interval_s: int = 900):
    """Periodically refresh trusted validator hotkeys from on-chain metagraph so new validators are accepted."""
    def _loop():
        sub = bt.Subtensor(network=network)
        while True:
            time.sleep(interval_s)
            try:
                mg = sub.read("metagraph", netuid=netuid)
                hks = set(mg.get("hotkeys", []))
                STATE["allowed_hotkeys"] = hks
                trusted = {hk: bt.CRYPTO_SR25519 for hk in static_trusted}
                for hk in hks:
                    trusted.setdefault(hk, bt.CRYPTO_SR25519)
                if trusted and STATE["hotkey_ss58"]:
                    bt.http_auth.configure_verifier(STATE["hotkey_ss58"], trusted_sender_schemes=trusted)
                    log.info("Refreshed metagraph verifier (%d trusted hotkeys)", len(trusted))
            except Exception as e:
                log.warning("metagraph refresh failed: %s", e)

    t = threading.Thread(target=_loop, daemon=True)
    t.start()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--wallet", default="owner")
    parser.add_argument("--hotkey", default="miner")
    parser.add_argument("--wallet-path", default=os.path.expanduser("~/.bittensor/wallets"))
    parser.add_argument("--netuid", type=int, default=None)
    parser.add_argument("--network", default="test")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8091)
    parser.add_argument("--external-ip", default=None, help="Public IP to publish via ServeAxon")
    parser.add_argument("--serve-axon", action="store_true", help="Publish ip:port on-chain with bt.ServeAxon")
    parser.add_argument("--trusted-validator", action="append", default=[], help="Trusted validator hotkey SS58 (sr25519)")
    parser.add_argument("--strict-metagraph", action="store_true")
    args = parser.parse_args()

    wallet = bt.Wallet(name=args.wallet, hotkey=args.hotkey, path=args.wallet_path)
    STATE["hotkey_ss58"] = wallet.hotkey.ss58_address
    STATE["allow_unregistered"] = not args.strict_metagraph

    trusted = {hk: bt.CRYPTO_SR25519 for hk in args.trusted_validator}
    if args.netuid is not None:
        sub = bt.Subtensor(network=args.network)
        mg = sub.read("metagraph", netuid=args.netuid)
        STATE["allowed_hotkeys"] = set(mg.get("hotkeys", []))
        for hk in STATE["allowed_hotkeys"]:
            trusted.setdefault(hk, bt.CRYPTO_SR25519)
        if args.serve_axon and args.external_ip:
            res = sub.execute(
                bt.ServeAxon(netuid=args.netuid, ip=args.external_ip, port=args.port, protocol=4, version=1),
                wallet,
            )
            log.info("ServeAxon published %s:%d -> %s", args.external_ip, args.port, res)
    if trusted:
        bt.http_auth.configure_verifier(STATE["hotkey_ss58"], trusted_sender_schemes=trusted)
    if args.netuid is not None:
        _start_metagraph_refresher(args.netuid, args.network, args.trusted_validator)

    log.info("Starting miner hotkey=%s on %s:%d (trusted=%d)", STATE["hotkey_ss58"], args.host, args.port, len(trusted))
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
