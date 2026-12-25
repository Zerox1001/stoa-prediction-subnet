"""
validator.py — Calibrated Prediction Scoring Subnet (Bittensor v11)

HTTP validator using `httpx` and `bt.http_auth.sign`.
Key properties:
  - Unclipped per-round Brier skill score (strictly proper in expectation).
  - Clipping to [0, inf) happens ONLY on the long-run EMA when setting weights.
  - Long EMA window (EMA_ALPHA = 0.01) separates skill from coin-flip variance.
  - Missing/invalid responses score 0.0 so dropouts cannot freeze an old score.
  - Per-asset round pacing prevents duplicate overlapping rounds on the same move.
  - Source-feed lock: if resolution sources differ from start sources, keep pending.
  - Rounds >60s past resolve_at are deleted without scoring.
  - Both `pending` rounds and `rolling_score` are persisted to disk.
"""

import argparse
import asyncio
import json
import logging
import os
import statistics
import time
import uuid
import httpx
import numpy as np
import requests
import bittensor as bt

from template.protocol import PredictionRequest
from template.scoring import brier_skill_score, sanitize_prob

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("validator")

ASSETS = ("BTCUSDT", "ETHUSDT", "SOLUSDT")
EMA_ALPHA = 0.01              # ~100-200 round effective window
RESOLVE_IN_SECONDS = 300      # 5 min for testing; raise for mainnet (e.g. 3600)
ROUND_INTERVAL_SECONDS = 300  # minimum gap between new rounds for the same asset
REQUEST_TIMEOUT = 10.0
STATE_FILE = "validator_state.json"


def _fetch_binance(asset: str) -> float:
    r = requests.get(
        "https://api.binance.com/api/v3/ticker/price",
        params={"symbol": asset},
        timeout=5,
    )
    r.raise_for_status()
    return float(r.json()["price"])


def _fetch_coinbase(asset: str) -> float:
    base = asset.replace("USDT", "").replace("USD", "")
    r = requests.get(
        f"https://api.coinbase.com/v2/prices/{base}-USD/spot",
        timeout=5,
    )
    r.raise_for_status()
    return float(r.json()["data"]["amount"])


def _fetch_kraken(asset: str) -> float:
    pair_map = {"BTCUSDT": "XBTUSD", "ETHUSDT": "ETHUSD", "SOLUSDT": "SOLUSD"}
    pair = pair_map.get(asset, asset.replace("USDT", "USD"))
    r = requests.get(
        "https://api.kraken.com/0/public/Ticker",
        params={"pair": pair},
        timeout=5,
    )
    r.raise_for_status()
    data = r.json()["result"]
    first_key = next(iter(data))
    return float(data[first_key]["c"][0])


def get_median_price(asset: str, require_feeds: tuple = ("binance", "coinbase", "kraken")):
    """Returns (median_price, sources_used)."""
    fetchers = {
        "binance": _fetch_binance,
        "coinbase": _fetch_coinbase,
        "kraken": _fetch_kraken,
    }
    prices = []
    used = []
    for name in require_feeds:
        fn = fetchers.get(name)
        if fn is None:
            continue
        try:
            prices.append(fn(asset))
            used.append(name)
        except Exception as e:
            log.warning("[price] %s failed for %s: %s", name, asset, e)
    if not prices:
        raise RuntimeError(f"All price feeds failed for {asset}")
    return statistics.median(prices), tuple(used)


def neuron_url(neuron, fallback_url: str | None = None) -> str | None:
    """Build http://ip:port from a metagraph neuron's on-chain axon info."""
    axon = getattr(neuron, "axon", None)
    if axon is not None:
        ip = getattr(axon, "ip", None)
        port = getattr(axon, "port", 0)
        if ip and ip != "0.0.0.0" and port and int(port) > 0:
            return f"http://{ip}:{int(port)}"
    return fallback_url


class PredictionValidator:

    def __init__(self, wallet: bt.Wallet, netuid: int, network: str = "test", miner_url: str | None = None):
        self.wallet = wallet
        self.netuid = netuid
        self.network = network
        self.miner_url = miner_url
        self.subtensor = bt.Subtensor(network=network)
        self.pending = {}
        self.rolling_score = {}
        self.last_round_ts = {}
        self.asset_idx = 0
        self.last_weight_set_ts = 0.0
        self._load_state()

    def _load_state(self):
        if not os.path.exists(STATE_FILE):
            return
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.rolling_score = {k: float(v) for k, v in data.get("rolling_score", {}).items()}
            self.pending = data.get("pending", {})
            self.last_round_ts = {k: float(v) for k, v in data.get("last_round_ts", {}).items()}
        except Exception as e:
            log.warning("failed to load %s: %s", STATE_FILE, e)

    def _save_state(self):
        try:
            with open(STATE_FILE, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "rolling_score": self.rolling_score,
                        "pending": self.pending,
                        "last_round_ts": self.last_round_ts,
                    },
                    f,
                    indent=2,
                )
        except Exception as e:
            log.warning("failed to save %s: %s", STATE_FILE, e)

    def _next_due_asset(self, now: float):
        for _ in range(len(ASSETS)):
            asset = ASSETS[self.asset_idx % len(ASSETS)]
            self.asset_idx += 1
            if now - self.last_round_ts.get(asset, 0.0) >= ROUND_INTERVAL_SECONDS:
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
        r = await client.post(f"{url.rstrip('/')}/predict", content=body, headers=headers, timeout=REQUEST_TIMEOUT)
        r.raise_for_status()
        return r.json()

    async def forward(self):
        await asyncio.sleep(5)
        now = time.time()
        asset = self._next_due_asset(now)
        if asset is None:
            await self._resolve_and_score()
            return

        resolve_at = now + RESOLVE_IN_SECONDS
        request_id = str(uuid.uuid4())

        try:
            price_now, sources = await asyncio.to_thread(get_median_price, asset)
        except Exception as e:
            log.error("skipping round (%s); price fetch failed: %s", asset, e)
            await self._resolve_and_score()
            return

        req = PredictionRequest(
            asset=asset,
            reference_ts=now,
            resolve_at=resolve_at,
            request_id=request_id,
        )
        body = req.model_dump_json().encode("utf-8")

        mg = self.subtensor.metagraph(self.netuid)
        active_hks = [n.hotkey for n in mg.neurons]
        preds = {}

        async with httpx.AsyncClient() as client:
            for n in mg.neurons:
                url = neuron_url(n, self.miner_url)
                if not url:
                    continue
                try:
                    data = await self._query_miner(client, url, n.hotkey, body)
                    if data.get("request_id") != request_id:
                        log.warning("miner %s returned mismatched request_id", n.hotkey[:8])
                        continue
                    p = sanitize_prob(data.get("prob_up"))
                    preds[n.hotkey] = p
                except Exception as e:
                    log.debug("miner %s skipped: %s", n.hotkey[:8], e)

        self.pending[request_id] = {
            "asset": asset,
            "ref_price": price_now,
            "sources": list(sources),
            "resolve_at": resolve_at,
            "preds": preds,
            "active_hks": active_hks,
        }
        self.last_round_ts[asset] = now
        self._save_state()
        log.info("issued round=%s asset=%s ref_price=%.2f preds=%d", request_id[:8], asset, price_now, len(preds))

        await self._resolve_and_score()

    async def _resolve_and_score(self):
        now = time.time()
        due_rounds = [rid for rid, data in self.pending.items() if now >= data["resolve_at"]]
        if not due_rounds:
            return

        any_scored = False
        for rid in due_rounds:
            data = self.pending[rid]
            if now - data["resolve_at"] > 60:
                log.warning("round=%s expired (>60s past resolve_at); deleted", rid[:8])
                del self.pending[rid]
                continue

            asset = data["asset"]
            sources = tuple(data.get("sources", ("binance", "coinbase", "kraken")))
            try:
                true_price, used_sources = await asyncio.to_thread(get_median_price, asset, sources)
            except Exception as e:
                log.warning("deferring resolution for %s: %s", asset, e)
                continue

            if tuple(used_sources) != sources:
                log.warning("round=%s source mismatch (%s != %s); keeping pending", rid[:8], used_sources, sources)
                continue

            ref_price = data["ref_price"]
            del self.pending[rid]

            if true_price == ref_price:
                log.info("round=%s %s tied at %s; skipped", rid[:8], asset, true_price)
                continue

            went_up = true_price > ref_price
            preds = data["preds"]
            for hotkey in data.get("active_hks", list(preds.keys())):
                score = brier_skill_score(preds[hotkey], went_up) if hotkey in preds else 0.0
                prev = self.rolling_score.get(hotkey, 0.0)
                self.rolling_score[hotkey] = EMA_ALPHA * score + (1.0 - EMA_ALPHA) * prev
                any_scored = True
                log.info(
                    "resolved round=%s %s hk=%s went_up=%s score=%.3f ema=%.4f",
                    rid[:8],
                    asset,
                    hotkey[:8],
                    went_up,
                    score,
                    self.rolling_score[hotkey],
                )

        if not any_scored:
            self._save_state()
            return

        mg = self.subtensor.metagraph(self.netuid)
        active_hotkeys = {n.hotkey for n in mg.neurons}
        self.rolling_score = {hk: s for hk, s in self.rolling_score.items() if hk in active_hotkeys}
        self._save_state()

        uids = [n.uid for n in mg.neurons]
        raw_weights = np.array(
            [max(0.0, self.rolling_score.get(n.hotkey, 0.0)) for n in mg.neurons],
            dtype=np.float32,
        )
        total = float(raw_weights.sum())
        if total > 0:
            norm = (raw_weights / total).tolist()
            res = bt.set_weights(
                netuid=self.netuid,
                weights=norm,
                uids=uids,
                wallet=self.wallet,
                network=self.network,
            )
            log.info("set_weights result: %s", res)

    async def run(self):
        log.info("Starting validator netuid=%d network=%s hk=%s", self.netuid, self.network, self.wallet.hotkey.ss58_address)
        while True:
            try:
                await self.forward()
            except Exception as e:
                log.exception("validator loop error: %s", e)
                await asyncio.sleep(5)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--wallet", default="owner")
    parser.add_argument("--hotkey", default="validator")
    parser.add_argument("--wallet-path", default=os.path.expanduser("~/.bittensor/wallets"))
    parser.add_argument("--netuid", type=int, required=True)
    parser.add_argument("--network", default="test")
    parser.add_argument("--miner-url", default="http://127.0.0.1:8091")
    args = parser.parse_args()

    wallet = bt.Wallet(name=args.wallet, hotkey=args.hotkey, path=args.wallet_path)
    validator = PredictionValidator(
        wallet=wallet,
        netuid=args.netuid,
        network=args.network,
        miner_url=args.miner_url,
    )
    asyncio.run(validator.run())


if __name__ == "__main__":
    main()
