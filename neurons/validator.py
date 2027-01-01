"""
validator.py — Hourly Volatility-Regime Prediction Subnet (Bittensor v11)

HTTP validator using `httpx` and `bt.http_auth.sign`.
Target: Label = 1 if the next full UTC hour's absolute log return is above
the median of the previous 168 hourly absolute log returns, else 0.

Key properties:
  - One round per asset per UTC hour, issued BEFORE `hour_start_ts` begins.
  - Both closes of every hourly return come from the same exchanges (per-exchange
    hourly closes, median across exchanges that cover the full window).
  - Unclipped per-round Brier skill score (strictly proper in expectation).
  - Long EMA window (EMA_ALPHA = 0.002) and data-backed margin (WEIGHT_MARGIN = 0.004)
    applied ONLY when converting long-run EMA scores to weights.
  - Missing/invalid responses score 0.0 so dropouts fade instead of freezing.
  - Due rounds are resolved before any new round is issued.
  - Miners are queried concurrently under a hard total timeout and a response
    size limit; no query is started and no answer is accepted at/after
    `hour_start_ts` (late answers count as missing).
  - Late rounds are scored from the candles of their own hour for up to 24h
    past `resolve_at`, and stay pending while candle data is unavailable.
  - Pending rounds, rolling_score, and last_round_hour are persisted to disk.
"""

import argparse
import asyncio
import ipaddress
import json
import logging
import os
import statistics
import time
import uuid
import httpx
import requests
import uvicorn
import bittensor as bt
from fastapi import FastAPI

from template.protocol import PredictionRequest
from template.scoring import (
    CLUSTER_WINDOW,
    EMA_ALPHA,
    HORIZON_GAP_HOURS,
    VOL_LOOKBACK_HOURS,
    WEIGHT_MARGIN,
    brier_skill_score,
    causal_baseline_prob,
    compute_abs_log_returns,
    compute_weights,
    ensemble_forecast,
    info_cutoff_ts,
    sanitize_prob,
    volatility_label,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("validator")

ASSETS = ("BTCUSDT", "ETHUSDT", "SOLUSDT")
HOUR_SECONDS = 3600
REQUEST_TIMEOUT = 10.0
QUERY_TOTAL_TIMEOUT = 15.0
MAX_RESPONSE_BYTES = 64 * 1024
MINER_HTTP_LIMITS = httpx.Limits(max_connections=None, max_keepalive_connections=None)
LATE_RESOLUTION_WINDOW_SECONDS = 24 * 3600
STATE_FILE = "validator_state.json"
ROUNDS_LOG_FILE = "public_rounds.jsonl"


def _miner_label(neuron: dict) -> str:
    """Short stable miner identifier for skip/timeout warnings: uid=... hk=... ."""
    hotkey = str(neuron.get("hotkey", "?"))
    return f"uid={neuron.get('uid', '?')} hk={hotkey[:8]}"


def _fetch_binance_hourly(asset: str, resolve_at: int, bars: int) -> dict[int, float]:
    """Return {open_ts_sec: close_price} for closed 1h Binance candles up to resolve_at."""
    end_ms = resolve_at * 1000 - 1
    r = requests.get(
        "https://api.binance.com/api/v3/klines",
        params={"symbol": asset, "interval": "1h", "endTime": end_ms, "limit": bars},
        timeout=10,
    )
    r.raise_for_status()
    return {int(k[0]) // 1000: float(k[4]) for k in r.json()}


def _fetch_coinbase_hourly(asset: str, resolve_at: int, bars: int) -> dict[int, float]:
    """Return {open_ts_sec: close_price} for closed 1h Coinbase candles up to resolve_at."""
    base = asset.replace("USDT", "").replace("USD", "")
    start = resolve_at - bars * HOUR_SECONDS
    r = requests.get(
        f"https://api.exchange.coinbase.com/products/{base}-USD/candles",
        params={"granularity": HOUR_SECONDS, "start": start, "end": resolve_at - 1},
        timeout=10,
    )
    r.raise_for_status()
    # Coinbase candle format: [time, low, high, open, close, volume]
    return {int(c[0]): float(c[4]) for c in r.json()}


def _fetch_kraken_hourly(asset: str, resolve_at: int, bars: int) -> dict[int, float]:
    """Return {open_ts_sec: close_price} for closed 1h Kraken candles up to resolve_at."""
    pair_map = {"BTCUSDT": "XBTUSD", "ETHUSDT": "ETHUSD", "SOLUSDT": "SOLUSD"}
    pair = pair_map.get(asset, asset.replace("USDT", "USD"))
    since = resolve_at - (bars + 2) * HOUR_SECONDS
    r = requests.get(
        "https://api.kraken.com/0/public/OHLC",
        params={"pair": pair, "interval": 60, "since": since},
        timeout=10,
    )
    r.raise_for_status()
    res = r.json()["result"]
    first_key = next(k for k in res if k != "last")
    # Kraken OHLC format: [time, open, high, low, close, vwap, volume, count]
    return {int(c[0]): float(c[4]) for c in res[first_key]}


def get_hourly_volatility_series(
    asset: str,
    hour_start_ts: int,
    lookback: int = VOL_LOOKBACK_HOURS,
    exchanges: tuple[str, ...] = ("binance", "coinbase", "kraken"),
    horizon_gap: int = 0,
):
    """
    Fetch closed hourly closes for `[hour_start_ts - (lookback + horizon_gap)*3600 .. hour_start_ts]`
    from each exchange. Only exchanges that have ALL required hourly closes
    (including both closes of the target hour) are included, guaranteeing both
    closes of every return come from the same exchange set.

    Returns (next_abs_return, past_abs_returns, sources_used), where:
      - `past_abs_returns` has length `lookback + horizon_gap`
      - `past_abs_returns[-lookback:]` are the `lookback` returns before `hour_start_ts` (for label)
      - `past_abs_returns[:lookback]` are the `lookback` returns strictly before `info_cutoff_ts` (for baseline)
    """
    fetchers = {
        "binance": _fetch_binance_hourly,
        "coinbase": _fetch_coinbase_hourly,
        "kraken": _fetch_kraken_hourly,
    }
    gap = int(horizon_gap)
    total_past = lookback + gap
    resolve_at = hour_start_ts + HOUR_SECONDS
    # Fetch total_past + 2 consecutive closes so we get `total_past` past returns + 1 target return
    required_ts = [hour_start_ts - (total_past + 1 - i) * HOUR_SECONDS for i in range(total_past + 2)]
    per_exchange_returns = []
    sources_used = []
    for name in exchanges:
        fn = fetchers.get(name)
        if fn is None:
            continue
        try:
            candle_map = fn(asset, resolve_at, total_past + 6)
            if all(ts in candle_map for ts in required_ts):
                closes = [candle_map[ts] for ts in required_ts]
                rets = compute_abs_log_returns(closes)
                if len(rets) == total_past + 1:
                    per_exchange_returns.append(rets)
                    sources_used.append(name)
        except Exception as e:
            log.warning("[oracle] %s failed for %s: %s", name, asset, e)

    if not per_exchange_returns:
        raise RuntimeError(f"No exchange had full {total_past + 2}h close series for {asset}")

    # Median across the same participating exchanges at every hour index
    median_rets = [
        float(statistics.median(series[i] for series in per_exchange_returns))
        for i in range(total_past + 1)
    ]
    return median_rets[-1], median_rets[:-1], tuple(sources_used)


def get_cutoff_baseline_prob(
    asset: str,
    hour_start_ts: int,
    lookback: int = VOL_LOOKBACK_HOURS,
    exchanges: tuple[str, ...] = ("binance", "coinbase", "kraken"),
    horizon_gap: int = HORIZON_GAP_HOURS,
) -> float:
    """
    Compute the validator's causal baseline probability for target hour `hour_start_ts`
    using ONLY closed candles strictly ending at `cutoff_ts = info_cutoff_ts(hour_start_ts, horizon_gap)`.
    Safe to call at round-issue time (before `hour_start_ts`).
    """
    fetchers = {
        "binance": _fetch_binance_hourly,
        "coinbase": _fetch_coinbase_hourly,
        "kraken": _fetch_kraken_hourly,
    }
    cutoff = info_cutoff_ts(hour_start_ts, horizon_gap)
    # Need `lookback + 1` consecutive closed candles ending at `cutoff` (open_ts = cutoff - (lookback+1)*3600 .. cutoff - 3600)
    required_ts = [cutoff - (lookback + 1 - i) * HOUR_SECONDS for i in range(lookback + 1)]
    per_exchange_returns = []
    for name in exchanges:
        fn = fetchers.get(name)
        if fn is None:
            continue
        try:
            candle_map = fn(asset, cutoff, lookback + 6)
            if all(ts in candle_map for ts in required_ts):
                closes = [candle_map[ts] for ts in required_ts]
                rets = compute_abs_log_returns(closes)
                if len(rets) == lookback:
                    per_exchange_returns.append(rets)
        except Exception as e:
            log.warning("[baseline] %s failed for %s: %s", name, asset, e)

    if not per_exchange_returns:
        raise RuntimeError(f"No exchange had full {lookback + 1}h cutoff series for {asset}")

    median_rets = [
        float(statistics.median(series[i] for series in per_exchange_returns))
        for i in range(lookback)
    ]
    return causal_baseline_prob(median_rets, lookback=lookback, horizon_gap=horizon_gap)


def neuron_url(axon, fallback_url: str | None = None) -> str | None:
    """Build http://ip:port from a metagraph axon dict/object (supports int or str IP)."""
    if axon is not None:
        if isinstance(axon, dict):
            ip = axon.get("ip")
            port = axon.get("port", 0)
        else:
            ip = getattr(axon, "ip", None)
            port = getattr(axon, "port", 0)
        if isinstance(ip, int):
            ip = str(ipaddress.ip_address(ip)) if ip > 0 else None
        if ip and ip != "0.0.0.0" and port and int(port) > 0:
            return f"http://{ip}:{int(port)}"
    return fallback_url


def read_metagraph_snapshot(subtensor, netuid: int) -> tuple[list[dict], str | None]:
    """Read v11.3.17 metagraph dict and return (neurons_list, owner_hotkey)."""
    mg = subtensor.read("metagraph", netuid=netuid)
    hotkeys = mg.get("hotkeys", [])
    axons = mg.get("axons", [None] * len(hotkeys))
    neurons = [
        {"uid": uid, "hotkey": hk, "axon": axons[uid] if uid < len(axons) else None}
        for uid, hk in enumerate(hotkeys)
    ]
    owner_hk = mg.get("owner_hotkey") or (hotkeys[0] if hotkeys else None)
    return neurons, owner_hk


def read_metagraph_neurons(subtensor, netuid: int) -> list[dict]:
    """Read v11.3.17 metagraph dict via subtensor.read('metagraph', netuid=...) and zip uid/hotkey/axon."""
    neurons, _ = read_metagraph_snapshot(subtensor, netuid)
    return neurons


def next_full_hour_ts(now: float) -> int:
    """UTC timestamp of the next full hour strictly after `now`."""
    return (int(now // HOUR_SECONDS) + 1) * HOUR_SECONDS


class PredictionValidator:

    def __init__(
        self,
        wallet: bt.Wallet,
        netuid: int,
        network: str = "test",
        miner_url: str | None = None,
        miner_urls: dict[str, str] | None = None,
        state_file: str = STATE_FILE,
        rounds_log: str = ROUNDS_LOG_FILE,
        api_port: int = 8090,
    ):
        self.wallet = wallet
        self.netuid = netuid
        self.network = network
        self.miner_url = miner_url
        self.miner_urls = dict(miner_urls or {})
        self.state_file = state_file
        self.rounds_log = rounds_log
        self.api_port = api_port
        self.subtensor = bt.Subtensor(network=network)
        self.pending = {}
        self.rolling_score = {}    # hotkey -> baseline-relative EMA
        self.rolling_score_05 = {} # hotkey -> 0.5-relative EMA
        self.pred_history = {}     # hotkey -> {round_id: prob_high_vol} (last CLUSTER_WINDOW rounds)
        self.last_round_hour = {}  # asset -> hour_start_ts already issued
        self.latest_forecasts = {} # asset -> latest consumer forecast snapshot
        self.latest_baseline = {}  # asset -> latest causal baseline prob
        self.asset_idx = 0
        self._load_state()

    def _load_state(self):
        path = getattr(self, "state_file", STATE_FILE)
        if not os.path.exists(path):
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.rolling_score = {k: float(v) for k, v in data.get("rolling_score", {}).items()}
            self.rolling_score_05 = {k: float(v) for k, v in data.get("rolling_score_05", {}).items()}
            self.pending = data.get("pending", {})
            self.last_round_hour = {k: int(v) for k, v in data.get("last_round_hour", {}).items()}
            self.pred_history = {
                hk: {rid: float(p) for rid, p in hist.items()}
                for hk, hist in data.get("pred_history", {}).items()
            }
        except Exception as e:
            log.warning("failed to load %s: %s", path, e)

    def _save_state(self):
        path = getattr(self, "state_file", STATE_FILE)
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "rolling_score": self.rolling_score,
                        "rolling_score_05": getattr(self, "rolling_score_05", {}),
                        "pending": self.pending,
                        "last_round_hour": self.last_round_hour,
                        "pred_history": getattr(self, "pred_history", {}),
                    },
                    f,
                    indent=2,
                )
        except Exception as e:
            log.warning("failed to save %s: %s", path, e)

    def build_consumer_app(self) -> FastAPI:
        """Read-only HTTP API exposing the live ensemble volatility forecast for DeFi LPs."""
        api = FastAPI(title="Stoa Volatility Subnet Consumer API")

        @api.get("/health")
        async def health():
            return {
                "status": "ok",
                "netuid": self.netuid,
                "network": self.network,
                "validator_hotkey": self.wallet.hotkey.ss58_address,
                "pending_rounds": len(self.pending),
                "tracked_hotkeys": len(self.rolling_score),
            }

        @api.get("/forecast")
        async def forecast():
            return {
                "netuid": self.netuid,
                "network": self.network,
                "ema_alpha": EMA_ALPHA,
                "weight_margin": WEIGHT_MARGIN,
                "forecasts": getattr(self, "latest_forecasts", {}),
            }

        return api

    def _append_public_round(self, record: dict):
        path = getattr(self, "rounds_log", ROUNDS_LOG_FILE)
        if not path:
            return
        try:
            with open(path, "a", encoding="utf-8") as f:
                f.write(json.dumps(record, sort_keys=True) + "\n")
        except Exception as e:
            log.warning("failed to append %s: %s", path, e)

    def _next_due_asset(self, target_hour: int):
        """Return an asset that has not yet had a round issued for `target_hour`."""
        for _ in range(len(ASSETS)):
            asset = ASSETS[self.asset_idx % len(ASSETS)]
            self.asset_idx += 1
            if self.last_round_hour.get(asset, 0) < target_hour:
                return asset
        return None

    async def _query_miner(self, client: httpx.AsyncClient, url: str, miner_hk: str, body: bytes):
        headers = bt.http_auth.sign(
            self.wallet,
            method="POST",
            path="/predict",
            body=body,
            receiver_ss58=miner_hk,
        )
        headers["Content-Type"] = "application/json"
        headers["Accept-Encoding"] = "identity"
        async with client.stream(
            "POST", f"{url.rstrip('/')}/predict", content=body, headers=headers, timeout=REQUEST_TIMEOUT
        ) as r:
            r.raise_for_status()
            if "content-encoding" in r.headers:
                content_encoding = r.headers["content-encoding"]
                raise ValueError(f"unexpected Content-Encoding: {content_encoding}")
            content_length = r.headers.get("content-length")
            if content_length is not None and content_length.isdigit() and int(content_length) > MAX_RESPONSE_BYTES:
                raise ValueError(f"response too large ({content_length} bytes > {MAX_RESPONSE_BYTES})")
            chunks = []
            total = 0
            async for chunk in r.aiter_bytes():
                total += len(chunk)
                if total > MAX_RESPONSE_BYTES:
                    raise ValueError(f"response exceeded {MAX_RESPONSE_BYTES} bytes")
                chunks.append(chunk)
        return json.loads(b"".join(chunks))

    async def _query_miners(
        self,
        neurons: list[dict],
        body: bytes,
        request_id: str,
        hour_start: float,
    ) -> dict[str, float]:
        """Query every miner concurrently under one hard total timeout bounded by `hour_start`.

        - No request is started once `hour_start` has passed.
        - Any answer arriving at or after `hour_start` is discarded (counted as missing).
        - Responses above `MAX_RESPONSE_BYTES` are rejected by `_query_miner`.
        """
        now = time.time()
        if now >= hour_start:
            log.warning(
                "hour_start=%d already passed; skipping %d miner queries (all missing)",
                int(hour_start),
                len(neurons),
            )
            return {}
        total_timeout = min(QUERY_TOTAL_TIMEOUT, max(0.0, hour_start - now))

        async with httpx.AsyncClient(limits=MINER_HTTP_LIMITS) as client:

            async def query_one(n: dict) -> tuple[str, float] | None:
                hk = n["hotkey"]
                if hk == self.wallet.hotkey.ss58_address:
                    return None
                label = _miner_label(n)
                url = getattr(self, "miner_urls", {}).get(hk) or neuron_url(n["axon"], self.miner_url)
                if not url:
                    log.warning("miner %s skipped: no axon URL configured", label)
                    return None
                try:
                    data = await self._query_miner(client, url, hk, body)
                except Exception as e:
                    log.warning(
                        "miner %s skipped: %s: %s (url=%s)",
                        label,
                        type(e).__name__,
                        e,
                        url,
                    )
                    return None
                if time.time() >= hour_start:
                    log.warning(
                        "miner %s answered at/after hour_start=%d; counted as missing",
                        label,
                        int(hour_start),
                    )
                    return None
                if not isinstance(data, dict):
                    log.warning(
                        "miner %s returned a non-object response (%s); counted as missing",
                        label,
                        type(data).__name__,
                    )
                    return None
                if data.get("request_id") != request_id:
                    log.warning(
                        "miner %s returned mismatched request_id (%r != %r); counted as missing",
                        label,
                        data.get("request_id"),
                        request_id,
                    )
                    return None
                try:
                    return hk, sanitize_prob(data.get("prob_high_vol"))
                except Exception as e:
                    log.warning(
                        "miner %s returned invalid probability: %s: %s; counted as missing",
                        label,
                        type(e).__name__,
                        e,
                    )
                    return None

            tasks = [asyncio.create_task(query_one(n)) for n in neurons]
            task_labels = {task: _miner_label(n) for task, n in zip(tasks, neurons)}
            if not tasks:
                return {}
            done, pending = await asyncio.wait(tasks, timeout=total_timeout)
            if pending:
                pending_labels = [task_labels[task] for task in pending]
                for task in pending:
                    task.cancel()
                await asyncio.gather(*pending, return_exceptions=True)
                for label in pending_labels:
                    log.warning(
                        "miner %s skipped: timeout after %.2fs total; counted as missing",
                        label,
                        total_timeout,
                    )
                log.warning(
                    "miner query timeout after %.2fs; %d miner(s) counted as missing: %s",
                    total_timeout,
                    len(pending),
                    ", ".join(pending_labels),
                )
            preds = {}
            for task in done:
                result = task.result()
                if result is not None:
                    preds[result[0]] = result[1]
            return preds

    async def forward(self):
        await asyncio.sleep(5)
        # Always resolve due rounds before issuing anything for the next hour.
        await self._resolve_and_score()

        now = time.time()
        hour_start = next_full_hour_ts(now)
        asset = self._next_due_asset(hour_start)
        if asset is None:
            return

        resolve_at = hour_start + HOUR_SECONDS
        request_id = str(uuid.uuid4())
        req = PredictionRequest(
            asset=asset,
            hour_start_ts=float(hour_start),
            resolve_at=float(resolve_at),
            request_id=request_id,
        )
        body = req.model_dump_json().encode("utf-8")

        neurons, owner_hk = read_metagraph_snapshot(self.subtensor, self.netuid)
        active_hks = [n["hotkey"] for n in neurons]
        miner_uids = {n["hotkey"]: n.get("uid") for n in neurons}
        preds = await self._query_miners(neurons, body, request_id, hour_start)

        cutoff_ts = info_cutoff_ts(hour_start, HORIZON_GAP_HOURS)
        try:
            base_p = await asyncio.to_thread(
                get_cutoff_baseline_prob, asset, hour_start, VOL_LOOKBACK_HOURS, ("binance", "coinbase", "kraken"), HORIZON_GAP_HOURS
            )
        except Exception as e:
            log.warning("cutoff baseline fetch failed for %s: %s", asset, e)
            base_p = None
        ens = ensemble_forecast(
            preds,
            self.rolling_score,
            active_hks,
            margin=WEIGHT_MARGIN,
            burn_hotkey=owner_hk,
            pred_history=getattr(self, "pred_history", None),
            rolling_scores_05=getattr(self, "rolling_score_05", None),
            baseline_prob=base_p,
        )
        if not hasattr(self, "latest_forecasts"):
            self.latest_forecasts = {}
        self.latest_forecasts[asset] = {
            "round_id": request_id,
            "hour_start_ts": hour_start,
            "cutoff_ts": cutoff_ts,
            "horizon_gap_hours": HORIZON_GAP_HOURS,
            "resolve_at": resolve_at,
            **ens,
        }

        self.pending[request_id] = {
            "asset": asset,
            "hour_start_ts": hour_start,
            "cutoff_ts": cutoff_ts,
            "horizon_gap_hours": HORIZON_GAP_HOURS,
            "baseline_prob": base_p,
            "resolve_at": resolve_at,
            "preds": preds,
            "active_hks": active_hks,
            "miner_uids": miner_uids,
        }
        self.last_round_hour[asset] = hour_start
        self._save_state()
        log.info(
            "issued round=%s asset=%s hour_start=%d cutoff_ts=%d horizon_gap=%d resolve_at=%d p_base=%s preds=%d",
            request_id[:8],
            asset,
            hour_start,
            cutoff_ts,
            HORIZON_GAP_HOURS,
            resolve_at,
            f"{base_p:.4f}" if base_p is not None else "None",
            len(preds),
        )

    async def _resolve_and_score(self):
        now = time.time()
        due_rounds = [rid for rid, data in self.pending.items() if now >= data["resolve_at"]]
        if not due_rounds:
            return

        any_scored = False
        for rid in due_rounds:
            data = self.pending[rid]
            if now - data["resolve_at"] > LATE_RESOLUTION_WINDOW_SECONDS:
                log.warning(
                    "round=%s expired (>%ds past resolve_at); deleted without scoring",
                    rid[:8],
                    LATE_RESOLUTION_WINDOW_SECONDS,
                )
                del self.pending[rid]
                continue

            asset = data["asset"]
            hour_start = int(data["hour_start_ts"])
            try:
                next_ret, past_rets, sources = await asyncio.to_thread(
                    get_hourly_volatility_series,
                    asset,
                    hour_start,
                    horizon_gap=HORIZON_GAP_HOURS,
                )
            except Exception as e:
                log.warning("deferring resolution for %s: %s", asset, e)
                continue

            del self.pending[rid]
            past_label = past_rets[-VOL_LOOKBACK_HOURS:]
            past_cutoff = past_rets[:VOL_LOOKBACK_HOURS]
            is_high_vol = volatility_label(next_ret, past_label)
            if is_high_vol is None:
                log.info("round=%s %s exact tie at median; skipped", rid[:8], asset)
                continue

            p_base = causal_baseline_prob(past_cutoff, horizon_gap=HORIZON_GAP_HOURS)
            if not hasattr(self, "latest_baseline"):
                self.latest_baseline = {}
            self.latest_baseline[asset] = p_base
            med_7d = float(statistics.median(past_label))
            preds = data["preds"]
            if not hasattr(self, "pred_history"):
                self.pred_history = {}
            if not hasattr(self, "rolling_score_05"):
                self.rolling_score_05 = {}
            round_scores = {}
            round_scores_05 = {}
            miner_uids = data.get("miner_uids", {})
            for hotkey in data.get("active_hks", list(preds.keys())):
                if hotkey in preds:
                    score = brier_skill_score(preds[hotkey], is_high_vol, baseline_prob=p_base)
                    score_05 = brier_skill_score(preds[hotkey], is_high_vol, baseline_prob=0.5)
                    round_scores[hotkey] = round(score, 6)
                    round_scores_05[hotkey] = round(score_05, 6)
                    hist = self.pred_history.setdefault(hotkey, {})
                    hist[rid] = round(float(preds[hotkey]), 6)
                    if len(hist) > CLUSTER_WINDOW:
                        oldest = next(iter(hist))
                        del hist[oldest]
                else:
                    score = 0.0
                    score_05 = 0.0
                    if hotkey != self.wallet.hotkey.ss58_address:
                        log.warning(
                            "miner uid=%s hk=%s missing prediction for round=%s %s; counted as missing (score=0.0)",
                            miner_uids.get(hotkey, "?"),
                            hotkey[:8],
                            rid[:8],
                            asset,
                        )
                prev = self.rolling_score.get(hotkey, 0.0)
                self.rolling_score[hotkey] = EMA_ALPHA * score + (1.0 - EMA_ALPHA) * prev
                prev_05 = self.rolling_score_05.get(hotkey, 0.0)
                self.rolling_score_05[hotkey] = EMA_ALPHA * score_05 + (1.0 - EMA_ALPHA) * prev_05
                any_scored = True
                log.info(
                    "resolved round=%s %s sources=%s hk=%s high_vol=%s p_base=%.3f score=%.3f ema=%.5f ema05=%.5f",
                    rid[:8],
                    asset,
                    sources,
                    hotkey[:8],
                    is_high_vol,
                    p_base,
                    score,
                    self.rolling_score[hotkey],
                    self.rolling_score_05[hotkey],
                )

            self._append_public_round(
                {
                    "round_id": rid,
                    "asset": asset,
                    "hour_start_ts": hour_start,
                    "cutoff_ts": info_cutoff_ts(hour_start, HORIZON_GAP_HOURS),
                    "horizon_gap_hours": HORIZON_GAP_HOURS,
                    "resolve_at": int(data["resolve_at"]),
                    "resolved_ts": round(time.time(), 3),
                    "sources": list(sources),
                    "next_abs_return": round(next_ret, 8),
                    "median_7d_return": round(med_7d, 8),
                    "outcome": bool(is_high_vol),
                    "baseline_prob": round(p_base, 6),
                    "predictions": {hk: round(float(p), 6) for hk, p in preds.items()},
                    "scores": round_scores,
                    "scores_05": round_scores_05,
                }
            )

        if not any_scored:
            self._save_state()
            return

        neurons, owner_hk = read_metagraph_snapshot(self.subtensor, self.netuid)
        active_hotkeys = {n["hotkey"] for n in neurons}
        self.rolling_score = {hk: s for hk, s in self.rolling_score.items() if hk in active_hotkeys}
        if hasattr(self, "rolling_score_05"):
            self.rolling_score_05 = {hk: s for hk, s in self.rolling_score_05.items() if hk in active_hotkeys}
        if hasattr(self, "pred_history"):
            self.pred_history = {hk: h for hk, h in self.pred_history.items() if hk in active_hotkeys}
        self._save_state()

        uids = [n["uid"] for n in neurons]
        hotkeys = [n["hotkey"] for n in neurons]
        norm = compute_weights(
            self.rolling_score,
            hotkeys,
            margin=WEIGHT_MARGIN,
            burn_hotkey=owner_hk,
            pred_history=getattr(self, "pred_history", None),
            rolling_scores_05=getattr(self, "rolling_score_05", None),
        )
        if sum(norm) > 0:
            if owner_hk in hotkeys and norm[hotkeys.index(owner_hk)] == 1.0:
                burn_uid = uids[hotkeys.index(owner_hk)]
                log.info(
                    "no miner above margin %.3f; burning 100%% weight to owner uid=%d (%s)",
                    WEIGHT_MARGIN,
                    burn_uid,
                    owner_hk[:8],
                )
            res = bt.set_weights(
                netuid=self.netuid,
                weights=norm,
                uids=uids,
                wallet=self.wallet,
                network=self.network,
            )
            log.info("set_weights result: %s", res)
        else:
            log.info("all weights zero and no burn hotkey found; skipping set_weights")

    async def run(self):
        log.info(
            "Starting validator netuid=%d network=%s hk=%s (EMA_ALPHA=%.3f, WEIGHT_MARGIN=%.3f, api_port=%d)",
            self.netuid,
            self.network,
            self.wallet.hotkey.ss58_address,
            EMA_ALPHA,
            WEIGHT_MARGIN,
            self.api_port,
        )
        api_task = None
        if self.api_port and self.api_port > 0:
            cfg = uvicorn.Config(self.build_consumer_app(), host="0.0.0.0", port=self.api_port, log_level="warning")
            server = uvicorn.Server(cfg)
            api_task = asyncio.create_task(server.serve())
        try:
            while True:
                try:
                    await self.forward()
                except Exception as e:
                    log.exception("validator loop error: %s", e)
                    await asyncio.sleep(5)
        finally:
            if api_task is not None:
                api_task.cancel()


def parse_miner_map(entries: list[str]) -> dict[str, str]:
    """Parse repeatable --miner-map HOTKEY=URL arguments into {hotkey: url}."""
    mapping = {}
    for item in entries:
        if "=" not in item:
            raise ValueError(f"Expected HOTKEY=URL in --miner-map, got: {item}")
        hk, url = item.split("=", 1)
        mapping[hk.strip()] = url.strip()
    return mapping


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--wallet", default="owner")
    parser.add_argument("--hotkey", default="validator")
    parser.add_argument("--wallet-path", default=os.path.expanduser("~/.bittensor/wallets"))
    parser.add_argument("--netuid", type=int, required=True)
    parser.add_argument("--network", default="test")
    parser.add_argument("--miner-url", default=None, help="Optional single fallback miner URL")
    parser.add_argument(
        "--miner-map",
        action="append",
        default=[],
        help="Map a specific local hotkey to its URL: HOTKEY=http://127.0.0.1:PORT (repeatable)",
    )
    parser.add_argument("--state-file", default=STATE_FILE)
    parser.add_argument("--rounds-log", default=ROUNDS_LOG_FILE)
    parser.add_argument("--api-port", type=int, default=8090, help="Consumer /forecast API port (0 to disable)")
    args = parser.parse_args()

    wallet = bt.Wallet(name=args.wallet, hotkey=args.hotkey, path=args.wallet_path)
    validator = PredictionValidator(
        wallet=wallet,
        netuid=args.netuid,
        network=args.network,
        miner_url=args.miner_url,
        miner_urls=parse_miner_map(args.miner_map),
        state_file=args.state_file,
        rounds_log=args.rounds_log,
        api_port=args.api_port,
    )
    asyncio.run(validator.run())


if __name__ == "__main__":
    main()
