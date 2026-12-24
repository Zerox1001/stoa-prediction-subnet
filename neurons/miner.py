"""
miner.py — Calibrated Prediction Scoring Subnet

Baseline momentum miner returning a calibrated `prob_up` in [0.0, 1.0].
"""

import time
import typing
import requests
import bittensor as bt

from template.protocol import PredictionSynapse
from template.scoring import momentum_to_prob
from template.base.miner import BaseMinerNeuron


def fetch_recent_return(asset: str = "BTCUSDT", lookback_minutes: int = 15) -> float:
    """Simple recent percentage return from Binance 1m klines."""
    r = requests.get(
        "https://api.binance.com/api/v3/klines",
        params={"symbol": asset, "interval": "1m", "limit": lookback_minutes},
        timeout=5,
    )
    r.raise_for_status()
    klines = r.json()
    if len(klines) < 2:
        return 0.0
    open_price = float(klines[0][1])
    close_price = float(klines[-1][4])
    if open_price <= 0:
        return 0.0
    return (close_price - open_price) / open_price


class PredictionMiner(BaseMinerNeuron):

    def __init__(self, config=None):
        super().__init__(config=config)

    async def forward(self, synapse: PredictionSynapse) -> PredictionSynapse:
        try:
            ret = fetch_recent_return(synapse.asset, lookback_minutes=15)
            prob_up = momentum_to_prob(ret)
        except Exception as e:
            bt.logging.warning(f"[miner] fallback to 0.50 due to error: {e}")
            prob_up = 0.50

        synapse.prob_up = round(prob_up, 4)
        bt.logging.info(
            f"[miner] asset={synapse.asset} req={synapse.request_id} prob_up={synapse.prob_up:.4f}"
        )
        return synapse

    async def blacklist(self, synapse: PredictionSynapse) -> typing.Tuple[bool, str]:
        if synapse.dendrite is None or synapse.dendrite.hotkey is None:
            return True, "Missing hotkey"
        if synapse.dendrite.hotkey not in self.metagraph.hotkeys:
            return True, "Unrecognized hotkey"
        return False, "Allowed"

    async def priority(self, synapse: PredictionSynapse) -> float:
        if synapse.dendrite is None or synapse.dendrite.hotkey is None:
            return 0.0
        uid = self.metagraph.hotkeys.index(synapse.dendrite.hotkey)
        return float(self.metagraph.S[uid])


if __name__ == "__main__":
    with PredictionMiner() as miner:
        while True:
            bt.logging.info("Miner running...")
            time.sleep(60)
