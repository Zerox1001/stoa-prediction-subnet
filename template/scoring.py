"""
scoring.py — Shared pure scoring & validation helpers.

Imported by validator, miner, simulation, and unit tests so there is a
single source of truth (no duplicated logic).
"""

import math


def brier_skill_score(prob_up: float, went_up: bool) -> float:
    """
    Strictly proper Brier skill score (UNCLIPPED per round).

    Range: [-3.0, 1.0].
      - Honest calibrated prob strictly maximizes expected score.
      - Always predicting 0.5 yields 0.0 every round.
      - Wrong confident call (e.g. 1.0 when down) yields -3.0.

    IMPORTANT: Clip to max(0.0, ema) ONLY when converting the long-run
    average to validator weights — never clip individual rounds.
    """
    y = 1.0 if went_up else 0.0
    brier = (prob_up - y) ** 2
    return 1.0 - (brier / 0.25)


def sanitize_prob(value) -> float:
    """Validate and return a finite probability in [0.0, 1.0], or raise ValueError."""
    p = float(value)
    if not math.isfinite(p) or not (0.0 <= p <= 1.0):
        raise ValueError(f"Invalid probability: {value}")
    return p


def momentum_to_prob(ret: float, scale: float = 150.0) -> float:
    """Map recent percentage return to a bounded probability in [0.05, 0.95]."""
    x = max(-50.0, min(50.0, scale * ret))
    prob = 1.0 / (1.0 + math.exp(-x))
    return max(0.05, min(0.95, prob))
