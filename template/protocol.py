"""
protocol.py — Calibrated Prediction Scoring Subnet (Bittensor v11)

Plain Pydantic request/response models sent over HTTP JSON and authenticated
with `bittensor.http_auth` signed headers.
"""

from typing import Optional
from pydantic import BaseModel, Field


class PredictionRequest(BaseModel):
    """Validator -> Miner: probability that `asset` rises from `reference_ts` to `resolve_at`."""

    asset: str = "BTCUSDT"
    reference_ts: float
    resolve_at: float
    request_id: str


class PredictionResponse(BaseModel):
    """Miner -> Validator: calibrated probability in [0.0, 1.0]."""

    request_id: str
    prob_up: Optional[float] = Field(default=None, ge=0.0, le=1.0)
