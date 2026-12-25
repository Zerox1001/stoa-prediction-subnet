"""
scoring.py — Shared volatility-regime labeling, scoring, and model helpers.

Single source of truth imported by validator, miner, simulation, and unit tests.
"""

import math
import statistics
from typing import Mapping, Optional, Sequence
import numpy as np

EMA_ALPHA = 0.002
WEIGHT_MARGIN = 0.006
VOL_LOOKBACK_HOURS = 168


def brier_skill_score(prob_high_vol: float, is_high_vol: bool) -> float:
    """
    Strictly proper Brier skill score (UNCLIPPED per round).

    Range: [-3.0, 1.0].
      - Honest calibrated prob strictly maximizes expected score.
      - Always predicting 0.5 yields 0.0 every round.
      - Wrong confident call (e.g. 1.0 when low vol) yields -3.0.

    IMPORTANT: Apply `max(0.0, ema - margin)` ONLY when converting the
    long-run EMA to validator weights — never clip individual rounds.
    """
    y = 1.0 if is_high_vol else 0.0
    brier = (prob_high_vol - y) ** 2
    return 1.0 - (brier / 0.25)


def sanitize_prob(value) -> float:
    """Validate and return a finite probability in [0.0, 1.0], or raise ValueError."""
    p = float(value)
    if not math.isfinite(p) or not (0.0 <= p <= 1.0):
        raise ValueError(f"Invalid probability: {value}")
    return p


def abs_log_return(prev_close: float, next_close: float) -> float:
    """Absolute log return between two consecutive hourly closes."""
    if prev_close <= 0 or next_close <= 0:
        raise ValueError("Closes must be strictly positive")
    return abs(math.log(next_close / prev_close))


def compute_abs_log_returns(closes: Sequence[float]) -> list[float]:
    """Compute hourly absolute log returns from a chronological sequence of closes."""
    if len(closes) < 2:
        return []
    return [abs_log_return(closes[i - 1], closes[i]) for i in range(1, len(closes))]


def volatility_label(
    next_abs_return: float,
    past_abs_returns: Sequence[float],
    lookback: int = VOL_LOOKBACK_HOURS,
) -> Optional[bool]:
    """
    Label = True if `next_abs_return` is strictly above the median of the
    previous `lookback` (default 168) hourly absolute log returns.
    Returns None on an exact tie (or if median <= 0) so ties are skipped.
    """
    if len(past_abs_returns) < lookback:
        raise ValueError(f"Need at least {lookback} past returns, got {len(past_abs_returns)}")
    window = past_abs_returns[-lookback:]
    med = float(statistics.median(window))
    if med <= 0.0 or next_abs_return == med:
        return None
    return next_abs_return > med


def extract_vol_features(
    past_abs_returns: Sequence[float],
    lookback: int = VOL_LOOKBACK_HOURS,
) -> list[float]:
    """
    Strictly causal 4-feature vector from the past `lookback` hourly |log returns|:
      [1.0, log1p(vol_1h / med_7d), log1p(mean_6h / med_7d), log1p(mean_24h / med_7d)]
    """
    if len(past_abs_returns) < lookback:
        raise ValueError(f"Need at least {lookback} past returns, got {len(past_abs_returns)}")
    window = past_abs_returns[-lookback:]
    med = float(statistics.median(window))
    if med <= 0.0:
        return [1.0, 0.0, 0.0, 0.0]
    r1 = window[-1] / med
    r6 = (sum(window[-6:]) / 6.0) / med
    r24 = (sum(window[-24:]) / 24.0) / med
    return [1.0, math.log1p(r1), math.log1p(r6), math.log1p(r24)]


def fit_vol_logreg(
    closes: Sequence[float],
    lookback: int = VOL_LOOKBACK_HOURS,
    lr: float = 0.2,
    steps: int = 150,
) -> list[float]:
    """
    Fit causal logistic regression weights on historical hourly closes.
    Every training row uses only returns strictly prior to the target hour.
    """
    rets = compute_abs_log_returns(closes)
    X_rows = []
    y_rows = []
    for t in range(lookback, len(rets)):
        past = rets[t - lookback : t]
        lbl = volatility_label(rets[t], past, lookback=lookback)
        if lbl is None:
            continue
        X_rows.append(extract_vol_features(past, lookback=lookback))
        y_rows.append(1.0 if lbl else 0.0)
    if len(X_rows) < 20:
        return [0.0, 0.0, 0.0, 0.0]

    X = np.array(X_rows, dtype=np.float64)
    y = np.array(y_rows, dtype=np.float64)
    w = np.zeros(X.shape[1], dtype=np.float64)
    for _ in range(steps):
        z = np.clip(X @ w, -20.0, 20.0)
        p = 1.0 / (1.0 + np.exp(-z))
        w -= lr * ((X.T @ (p - y)) / len(y))
    return w.tolist()


def predict_vol_prob(
    past_abs_returns: Sequence[float],
    weights: Sequence[float],
    lookback: int = VOL_LOOKBACK_HOURS,
) -> float:
    """Predict calibrated P(next hour |log return| > 7d median) bounded in [0.05, 0.95]."""
    feats = extract_vol_features(past_abs_returns, lookback=lookback)
    z = sum(f * w for f, w in zip(feats, weights))
    z = max(-20.0, min(20.0, z))
    p = 1.0 / (1.0 + math.exp(-z))
    return max(0.05, min(0.95, p))


def compute_weights(
    rolling_scores: Mapping[str, float],
    hotkeys: Sequence[str],
    margin: float = WEIGHT_MARGIN,
) -> list[float]:
    """
    Convert long-run EMA scores to normalized weights via `max(0.0, ema - margin)`.
    Returns all zeros if no hotkey exceeds `margin`.
    """
    raw = [max(0.0, float(rolling_scores.get(hk, 0.0)) - margin) for hk in hotkeys]
    total = sum(raw)
    if total <= 0.0:
        return [0.0 for _ in hotkeys]
    return [w / total for w in raw]
