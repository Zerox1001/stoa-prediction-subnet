"""
protocol.py — Calibrated Prediction Scoring Subnet

Defines the Synapse exchanged between Validators and Miners over Bittensor.
"""

import bittensor as bt
from typing import Optional


class PredictionSynapse(bt.Synapse):
    """
    Validator -> Miner: "What is the probability that `asset` will be higher
    at `resolve_at` (Unix seconds) than at `reference_ts`?"

    Miner -> Validator: fills in `prob_up` in [0.0, 1.0].
    """

    # ---- Filled by the Validator ----
    asset: str = "BTCUSDT"
    reference_ts: Optional[float] = None
    resolve_at: Optional[float] = None
    request_id: Optional[str] = None

    # ---- Filled by the Miner ----
    prob_up: Optional[float] = None  # calibrated probability in [0.0, 1.0]

    def deserialize(self) -> "PredictionSynapse":
        return self
