"""
scoring.py — Shared volatility-regime labeling, scoring, and model helpers.

Single source of truth imported by validator, miner, simulation, and unit tests.
"""

import math
import statistics
from typing import Mapping, Optional, Sequence
import numpy as np

EMA_ALPHA = 0.002
WEIGHT_MARGIN = 0.004
VOL_LOOKBACK_HOURS = 168
HORIZON_GAP_HOURS = 1  # rounds issue ~1h before hour_start; cutoff = hour_start - 3600
CLUSTER_EPS = 0.015
CLUSTER_MIN_OVERLAP = 10
CLUSTER_WINDOW = 50


def info_cutoff_ts(hour_start_ts: float, horizon_gap: int = HORIZON_GAP_HOURS) -> int:
    """Single information cutoff (UTC seconds) shared by miner features, training, and baseline."""
    return int(hour_start_ts) - int(horizon_gap) * 3600


def causal_baseline_prob(
    past_abs_returns: Sequence[float],
    lookback: int = VOL_LOOKBACK_HOURS,
    horizon_gap: int = HORIZON_GAP_HOURS,
) -> float:
    """
    Simple strictly causal baseline forecast computed by the validator from
    the `lookback` (168) hourly |log returns| strictly before `info_cutoff_ts`:
      - last_high: 1.0 if last known closed hour (at cutoff) > 7d median else 0.0
      - hod_rate:  Laplace-smoothed rate at the TARGET UTC hour over the past 7 days
                   (offset `horizon_gap % 24` in the 168h window ending at cutoff)
    """
    if len(past_abs_returns) < lookback:
        raise ValueError(f"Need at least {lookback} past returns, got {len(past_abs_returns)}")
    window = past_abs_returns[-lookback:]
    med = float(statistics.median(window))
    if med <= 0.0:
        return 0.50
    last_high = 1.0 if window[-1] > med else 0.0
    hod_offset = int(horizon_gap) % 24
    same_hod = window[hod_offset::24]
    hod_hits = sum(1.0 for v in same_hod if v > med)
    hod_rate = (hod_hits + 1.0) / (len(same_hod) + 2.0)
    p = 0.50 + 0.12 * (last_high - 0.50) + 0.35 * (hod_rate - 0.50)
    return max(0.05, min(0.95, p))


def brier_skill_score(
    prob_high_vol: float,
    is_high_vol: bool,
    baseline_prob: float = 0.5,
) -> float:
    """
    Strictly proper baseline-relative Brier skill score (UNCLIPPED per round):
      score = (baseline_brier - miner_brier) / 0.25

    - Copying `baseline_prob` yields exact 0.0 every round.
    - When `baseline_prob == 0.5`, reduces identically to `1.0 - (p - y)^2 / 0.25`.
    - Honest calibrated probabilities strictly maximize expected score.
    - Apply `max(0.0, ema - margin)` ONLY at weight-setting, never per round.
    """
    y = 1.0 if is_high_vol else 0.0
    brier_base = (baseline_prob - y) ** 2
    brier_miner = (prob_high_vol - y) ** 2
    return (brier_base - brier_miner) / 0.25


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
    horizon_gap: int = HORIZON_GAP_HOURS,
) -> list[float]:
    """
    Strictly causal 5-feature vector from the `lookback` hourly |log returns|
    ending at `info_cutoff_ts` (`horizon_gap` hours before `hour_start_ts`):
      [1.0, log1p(vol_1h/med), log1p(mean_6h/med), log1p(mean_24h/med), hod_rate - 0.5]
    where `hod_rate` always refers to the TARGET UTC hour (`window[horizon_gap % 24 :: 24]`).
    """
    if len(past_abs_returns) < lookback:
        raise ValueError(f"Need at least {lookback} past returns, got {len(past_abs_returns)}")
    window = past_abs_returns[-lookback:]
    med = float(statistics.median(window))
    if med <= 0.0:
        return [1.0, 0.0, 0.0, 0.0, 0.0]
    r1 = window[-1] / med
    r6 = (sum(window[-6:]) / 6.0) / med
    r24 = (sum(window[-24:]) / 24.0) / med
    hod_offset = int(horizon_gap) % 24
    same_hod = window[hod_offset::24]
    hod_rate = (sum(1.0 for v in same_hod if v > med) + 1.0) / (len(same_hod) + 2.0)
    return [1.0, math.log1p(r1), math.log1p(r6), math.log1p(r24), hod_rate - 0.5]


def fit_vol_logreg(
    closes: Sequence[float],
    lookback: int = VOL_LOOKBACK_HOURS,
    lr: float = 0.2,
    steps: int = 150,
    horizon_gap: int = HORIZON_GAP_HOURS,
) -> list[float]:
    """
    Fit causal logistic regression weights on historical hourly closes for the
    exact live horizon: for each target return `rets[t]`, features use ONLY
    returns strictly prior to `t - horizon_gap` (last known candle ends
    `horizon_gap` hours before target `t` starts) and `hod_rate` targets hour `t`.
    """
    rets = compute_abs_log_returns(closes)
    gap = int(horizon_gap)
    X_rows = []
    y_rows = []
    for t in range(lookback + gap, len(rets)):
        past_for_label = rets[t - lookback : t]
        lbl = volatility_label(rets[t], past_for_label, lookback=lookback)
        if lbl is None:
            continue
        past_at_cutoff = rets[t - lookback - gap : t - gap]
        X_rows.append(extract_vol_features(past_at_cutoff, lookback=lookback, horizon_gap=gap))
        y_rows.append(1.0 if lbl else 0.0)
    if len(X_rows) < 20:
        return [0.0, 0.0, 0.0, 0.0, 0.0]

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
    horizon_gap: int = HORIZON_GAP_HOURS,
) -> float:
    """Predict calibrated P(next hour |log return| > 7d median) bounded in [0.05, 0.95]."""
    feats = extract_vol_features(past_abs_returns, lookback=lookback, horizon_gap=horizon_gap)
    z = sum(f * w for f, w in zip(feats, weights))
    z = max(-20.0, min(20.0, z))
    p = 1.0 / (1.0 + math.exp(-z))
    return max(0.05, min(0.95, p))


def cluster_sizes(
    pred_history: Mapping[str, Mapping[str, float]],
    hotkeys: Sequence[str],
    eps: float = CLUSTER_EPS,
    min_overlap: int = CLUSTER_MIN_OVERLAP,
) -> dict[str, int]:
    """
    Group hotkeys whose rolling predictions match within `eps` mean absolute
    difference over at least `min_overlap` shared round IDs.
    Returns `{hotkey: cluster_size}` via connected components (Union-Find).
    """
    hks = list(hotkeys)
    parent = {hk: hk for hk in hks}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i in range(len(hks)):
        a = hks[i]
        hist_a = pred_history.get(a)
        if not hist_a:
            continue
        for j in range(i + 1, len(hks)):
            b = hks[j]
            hist_b = pred_history.get(b)
            if not hist_b:
                continue
            shared = hist_a.keys() & hist_b.keys()
            if len(shared) < min_overlap:
                continue
            mad = sum(abs(float(hist_a[r]) - float(hist_b[r])) for r in shared) / len(shared)
            if mad <= eps:
                ra, rb = find(a), find(b)
                if ra != rb:
                    parent[rb] = ra

    counts: dict[str, int] = {}
    for hk in hks:
        root = find(hk)
        counts[root] = counts.get(root, 0) + 1
    return {hk: counts[find(hk)] for hk in hks}


def compute_weights(
    rolling_scores: Mapping[str, float],
    hotkeys: Sequence[str],
    margin: float = WEIGHT_MARGIN,
    burn_hotkey: Optional[str] = None,
    pred_history: Optional[Mapping[str, Mapping[str, float]]] = None,
    cluster_eps: float = CLUSTER_EPS,
    min_overlap: int = CLUSTER_MIN_OVERLAP,
    rolling_scores_05: Optional[Mapping[str, float]] = None,
) -> list[float]:
    """
    Convert long-run EMA scores to normalized weights via `max(0.0, eff_ema - margin)`.

    - Dual-EMA guard: when `rolling_scores_05` is provided, a miner qualifies ONLY if
      BOTH its baseline-relative EMA (`rolling_scores`) AND its 0.5-relative EMA
      (`rolling_scores_05`) exceed `margin`; its effective score is `min(ema_base, ema_05)`.
      This permanently blocks a constant-0.50 camper (`ema_05 == 0.0`) from earning weight
      even when the validator baseline has a bad streak.
    - If `burn_hotkey` is provided, it is excluded from miner competition.
    - If `pred_history` is provided, positive-weight miners whose rolling forecasts
      are within `cluster_eps` MAD share one cluster credit (`raw_i / |cluster|`).
    - When no miner qualifies and `burn_hotkey` is in `hotkeys`, 100% weight (1.0)
      is assigned to `burn_hotkey` (the subnet burn/owner UID).
    """
    raw = []
    for hk in hotkeys:
        if burn_hotkey is not None and hk == burn_hotkey:
            raw.append(0.0)
            continue
        ema_base = float(rolling_scores.get(hk, 0.0))
        eff = min(ema_base, float(rolling_scores_05.get(hk, 0.0))) if rolling_scores_05 is not None else ema_base
        raw.append(max(0.0, eff - margin))

    if pred_history is not None:
        positive_hks = [hk for hk, w in zip(hotkeys, raw) if w > 0.0]
        if len(positive_hks) > 1:
            sizes = cluster_sizes(pred_history, positive_hks, eps=cluster_eps, min_overlap=min_overlap)
            raw = [w / sizes[hk] if (w > 0.0 and hk in sizes) else w for hk, w in zip(hotkeys, raw)]

    total = sum(raw)
    if total > 0.0:
        return [w / total for w in raw]
    if burn_hotkey is not None and burn_hotkey in hotkeys:
        return [1.0 if hk == burn_hotkey else 0.0 for hk in hotkeys]
    return [0.0 for _ in hotkeys]


def ensemble_forecast(
    predictions: Mapping[str, float],
    rolling_scores: Mapping[str, float],
    hotkeys: Sequence[str],
    margin: float = WEIGHT_MARGIN,
    burn_hotkey: Optional[str] = None,
    pred_history: Optional[Mapping[str, Mapping[str, float]]] = None,
    rolling_scores_05: Optional[Mapping[str, float]] = None,
    baseline_prob: Optional[float] = None,
) -> dict:
    """
    Compute the consumer-facing skill-weighted (dual-EMA + Sybil-deduplicated)
    next-hour P(high_vol) ensemble from miner predictions.
    If nobody qualifies above `margin` on both EMAs, returns `baseline_prob`
    with `mode="baseline_fallback"`.
    """
    weights = compute_weights(
        rolling_scores,
        hotkeys,
        margin=margin,
        burn_hotkey=burn_hotkey,
        pred_history=pred_history,
        rolling_scores_05=rolling_scores_05,
    )
    weighted_sum = 0.0
    weight_used = 0.0
    active_miners = 0
    for hk, w in zip(hotkeys, weights):
        if burn_hotkey is not None and hk == burn_hotkey:
            continue
        if w > 0.0 and hk in predictions:
            weighted_sum += w * float(predictions[hk])
            weight_used += w
            active_miners += 1

    if weight_used > 0.0:
        return {
            "ensemble_prob_high_vol": round(weighted_sum / weight_used, 4),
            "baseline_prob": round(float(baseline_prob), 4) if baseline_prob is not None else None,
            "mode": "skill_weighted",
            "weighted_miners": active_miners,
            "total_responded": len(predictions),
        }

    vals = [float(v) for hk, v in predictions.items() if hk != burn_hotkey]
    fallback_p = round(float(baseline_prob), 4) if baseline_prob is not None else 0.5
    return {
        "ensemble_prob_high_vol": fallback_p,
        "baseline_prob": fallback_p,
        "mode": "baseline_fallback",
        "note": "no miner above dual-EMA margin; returning validator causal baseline",
        "weighted_miners": 0,
        "total_responded": len(vals),
    }
