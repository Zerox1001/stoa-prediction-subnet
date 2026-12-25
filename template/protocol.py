"""
protocol.py — Hourly Volatility-Regime Prediction Subnet (Bittensor v11)

Plain Pydantic request/response models sent over HTTP JSON and authenticated
with `bittensor.http_auth` signed headers.
"""

from typing import Optional
from pydantic import BaseModel, Field


class PredictionRequest(BaseModel):
    """
    Validator -> Miner (issued before `hour_start_ts` begins):
    "What is the probability that `asset`'s absolute log return over the full
    hour [hour_start_ts, resolve_at] exceeds the median of the previous 168
    hourly absolute log returns?"
    """

    asset: str = "BTCUSDT"
    hour_start_ts: float
    resolve_at: float
    request_id: str


class PredictionResponse(BaseModel):
    """Miner -> Validator: calibrated probability in [0.0, 1.0]."""

    request_id: str
    prob_high_vol: Optional[float] = Field(default=None, ge=0.0, le=1.0)
