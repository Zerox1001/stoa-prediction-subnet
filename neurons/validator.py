"""
validator.py — Calibrated Prediction Scoring Subnet

Key properties:
  - Unclipped per-round Brier skill score (strictly proper in expectation).
  - Clipping to [0, inf) happens ONLY on the long-run EMA when setting weights.
  - Long EMA window (EMA_ALPHA = 0.01) separates skill from coin-flip variance.
  - Missing/invalid responses score 0.0 so dropouts cannot freeze an old score.
  - Per-asset round pacing prevents duplicate overlapping rounds on the same move.
  - Both `pending` rounds and `rolling_score` are persisted to disk.
"""

import asyncio
import json
import os
import statistics
import time
import uuid
import numpy as np
import requests
import bittensor as bt

from template.protocol import PredictionSynapse
from template.scoring import brier_skill_score, sanitize_prob
from template.base.validator import BaseValidatorNeuron

ASSETS = ("BTCUSDT", "ETHUSDT", "SOLUSDT")
EMA_ALPHA = 0.01              # ~100–200 round effective window
RESOLVE_IN_SECONDS = 300      # 5 min for testing; raise for mainnet (e.g. 3600)
ROUND_INTERVAL_SECONDS = 300  # minimum gap between new rounds for the same asset
REQUEST_TIMEOUT = 10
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
    """
    Returns (median_price, sources_used).
    Callers can pass the same `sources_used` at resolution so a dropped feed
    does not silently mix USDT and USD quotes between start and end of a round.
    """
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
            bt.logging.warning(f"[price] {name} failed for {asset}: {e}")
    if not prices:
        raise RuntimeError(f"All price feeds failed for {asset}")
    return statistics.median(prices), tuple(used)


class PredictionValidator(BaseValidatorNeuron):

    def __init__(self, config=None):
        super().__init__(config=config)
        self.pending = {}        # round_id -> {asset, ref_price, sources, resolve_at, preds{hk: p}, active_hks[]}
        self.rolling_score = {}  # hotkey -> unclipped EMA Brier skill score
        self.last_round_ts = {}  # asset -> Unix timestamp of last issued round
        self.asset_idx = 0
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
            bt.logging.warning(f"[validator] failed to load {STATE_FILE}: {e}")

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
            bt.logging.warning(f"[validator] failed to save {STATE_FILE}: {e}")

    def _next_due_asset(self, now: float):
        """Return the next asset whose pacing interval has elapsed, or None."""
        for _ in range(len(ASSETS)):
            asset = ASSETS[self.asset_idx % len(ASSETS)]
            self.asset_idx += 1
            if now - self.last_round_ts.get(asset, 0.0) >= ROUND_INTERVAL_SECONDS:
                return asset
        return None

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
            bt.logging.error(f"[validator] skipping round ({asset}); price fetch failed: {e}")
            await self._resolve_and_score()
            return

        synapse = PredictionSynapse(
            asset=asset,
            reference_ts=now,
            resolve_at=resolve_at,
            request_id=request_id,
        )

        responses = await self.dendrite(
            axons=self.metagraph.axons,
            synapse=synapse,
            deserialize=True,
            timeout=REQUEST_TIMEOUT,
        )

        active_hks = list(self.metagraph.hotkeys)
        preds = {}
        for uid, resp in zip(self.metagraph.uids.tolist(), responses):
            if resp is None or resp.prob_up is None:
                continue
            try:
                p = sanitize_prob(resp.prob_up)
            except (TypeError, ValueError):
                continue
            preds[self.metagraph.hotkeys[uid]] = p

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
                bt.logging.warning(f"[validator] round={rid[:8]} expired (>60s past resolve_at); deleted")
                del self.pending[rid]
                continue

            asset = data["asset"]
            sources = tuple(data.get("sources", ("binance", "coinbase", "kraken")))
            try:
                true_price, used_sources = await asyncio.to_thread(get_median_price, asset, sources)
            except Exception as e:
                bt.logging.warning(f"[validator] deferring resolution for {asset}: {e}")
                continue

            if tuple(used_sources) != sources:
                bt.logging.warning(
                    f"[validator] round={rid[:8]} source mismatch ({used_sources} != {sources}); keeping pending"
                )
                continue

            ref_price = data["ref_price"]
            del self.pending[rid]

            if true_price == ref_price:
                bt.logging.info(f"[validator] round={rid[:8]} {asset} tied at {true_price}; skipped")
                continue

            went_up = true_price > ref_price
            preds = data["preds"]
            # Score every hotkey that was active when the round was issued;
            # missing/invalid responses get 0.0 so dropouts fade instead of freezing.
            for hotkey in data.get("active_hks", list(preds.keys())):
                if hotkey in preds:
                    score = brier_skill_score(preds[hotkey], went_up)
                else:
                    score = 0.0
                prev = self.rolling_score.get(hotkey, 0.0)
                self.rolling_score[hotkey] = EMA_ALPHA * score + (1.0 - EMA_ALPHA) * prev
                any_scored = True

        if not any_scored:
            self._save_state()
            return

        active_hotkeys = set(self.metagraph.hotkeys)
        self.rolling_score = {hk: s for hk, s in self.rolling_score.items() if hk in active_hotkeys}
        self._save_state()

        # Clip to >= 0 ONLY here when converting long-run EMA scores to weights
        uids = self.metagraph.uids
        raw_weights = np.array(
            [max(0.0, self.rolling_score.get(self.metagraph.hotkeys[i], 0.0)) for i in range(len(uids))],
            dtype=np.float32,
        )
        total = float(raw_weights.sum())
        if total > 0:
            self.scores = raw_weights / total


if __name__ == "__main__":
    with PredictionValidator() as validator:
        validator.run()
