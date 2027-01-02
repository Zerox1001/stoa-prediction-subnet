"""
Offline weight replay and 3rd-benchmark (recent high-volatility share) experiment.

Branch: offline-weight-scenarios (offline only; does not modify main or the live server).
1. Replays const_058 and const_042 together with recorded UID 1 (uid1) and UID 3 (fexx).
2. Tests a strictly causal 3rd benchmark: recent share of high-volatility hours
   computed only from closed candles ending at cutoff_ts = hour_start_ts - 3600.
   Selects the lookback strictly on historical data before 2026-12-30 00:00 UTC,
   then evaluates its effect on the 249 later live rounds (>= 2026-12-30 00:00 UTC).
"""

import datetime
import json
import time
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import requests

from template.scoring import (
    CLUSTER_EPS,
    CLUSTER_MIN_OVERLAP,
    CLUSTER_WINDOW,
    EMA_ALPHA,
    HORIZON_GAP_HOURS,
    VOL_LOOKBACK_HOURS,
    WEIGHT_MARGIN,
    brier_skill_score,
    causal_baseline_prob,
    cluster_sizes,
    compute_abs_log_returns,
    compute_weights,
    volatility_label,
)

ROOT = Path(__file__).resolve().parent
LOG = ROOT / "public_rounds.jsonl"
DEPLOY_TS = 1798581987
DEC30_TS = 1798588800  # 2026-12-30 00:00:00 UTC
UID1 = "5DetueuWWqWcxdyXNzmnQnSM9Qb1ss6NwU7guKh2EUdxKJZg"
UID3 = "5Eh3NLRaMu3mfmD16wE3zAyph79VtWPMeyvWX2dDHrQ14ZkJ"
OWNER = "owner_burn"

ASSETS = ("BTC", "ETH", "SOL")
COINBASE_PRODUCTS = {"BTC": "BTC-USD", "ETH": "ETH-USD", "SOL": "SOL-USD"}
LOOKBACK_CANDIDATES = (24, 48, 72, 168, 336)


def load_live_records() -> List[dict]:
    with LOG.open(encoding="utf-8") as stream:
        rows = [json.loads(line) for line in stream if line.strip()]
    return [
        row
        for row in rows
        if int(row.get("horizon_gap_hours", 0)) == 1
        and int(row.get("cutoff_ts", 0)) >= DEPLOY_TS
    ]


def fetch_coinbase_hourly(asset: str, start_ts: int, end_ts: int) -> Dict[int, float]:
    """Fetch hourly candle closes keyed by candle open timestamp (UTC seconds)."""
    product = COINBASE_PRODUCTS[asset]
    url = f"https://api.exchange.coinbase.com/products/{product}/candles"
    closes: Dict[int, float] = {}
    step = 300 * 3600  # Coinbase max 300 candles per request
    cur = start_ts
    while cur < end_ts:
        chunk_end = min(cur + step, end_ts)
        resp = requests.get(
            url,
            params={
                "granularity": 3600,
                "start": datetime.datetime.fromtimestamp(cur, datetime.timezone.utc).isoformat(),
                "end": datetime.datetime.fromtimestamp(chunk_end, datetime.timezone.utc).isoformat(),
            },
            timeout=15,
        )
        resp.raise_for_status()
        for row in resp.json():
            # [time, low, high, open, close, volume]
            ts = int(row[0])
            closes[ts] = float(row[4])
        cur = chunk_end
        time.sleep(0.15)
    return dict(sorted(closes.items()))


def recent_high_vol_rate(
    past_abs_returns: Sequence[float],
    rate_lookback: int,
    vol_lookback: int = VOL_LOOKBACK_HOURS,
) -> float:
    """
    Strictly causal 3rd benchmark: recent share of high-volatility hours
    over the last `rate_lookback` hours ending at cutoff_ts.
    Each hour k is labeled against its own prior `vol_lookback` (168) hours.
    """
    needed = vol_lookback + rate_lookback
    if len(past_abs_returns) < needed:
        raise ValueError(f"Need {needed} past returns, got {len(past_abs_returns)}")
    n = len(past_abs_returns)
    hits = 0
    valid = 0
    for k in range(n - rate_lookback, n):
        lbl = volatility_label(
            past_abs_returns[k],
            past_abs_returns[k - vol_lookback : k],
            lookback=vol_lookback,
        )
        if lbl is None:
            continue
        valid += 1
        if lbl:
            hits += 1
    if valid == 0:
        return 0.50
    p = (hits + 1.0) / (valid + 2.0)
    return max(0.05, min(0.95, p))


def compute_weights_3bench(
    ema_base: Dict[str, float],
    ema_05: Dict[str, float],
    ema_recent: Optional[Dict[str, float]],
    hotkeys: Sequence[str],
    history: Dict[str, Dict[str, float]],
) -> Tuple[Dict[str, float], Dict[str, bool], Dict[str, float]]:
    """Compute weights using min(ema_base, ema_05[, ema_recent]) with cluster dedup and burn."""
    eff_ema: Dict[str, float] = {}
    for hk in hotkeys:
        vals = [ema_base[hk], ema_05[hk]]
        if ema_recent is not None:
            vals.append(ema_recent[hk])
        eff_ema[hk] = min(vals)

    if ema_recent is None:
        w_list = compute_weights(
            ema_base,
            hotkeys,
            margin=WEIGHT_MARGIN,
            burn_hotkey=OWNER,
            pred_history=history,
            rolling_scores_05=ema_05,
        )
    else:
        # Pass eff_ema as both rolling_scores and rolling_scores_05 so compute_weights
        # applies the exact same margin, cluster_sizes, and burn_hotkey logic.
        w_list = compute_weights(
            eff_ema,
            hotkeys,
            margin=WEIGHT_MARGIN,
            burn_hotkey=OWNER,
            pred_history=history,
            rolling_scores_05=eff_ema,
        )
    weights = dict(zip(hotkeys, w_list))
    qualified = {hk: hk != OWNER and eff_ema[hk] > WEIGHT_MARGIN for hk in hotkeys}
    return weights, qualified, eff_ema


def build_returns_index(closes_by_ts: Dict[int, float]) -> Tuple[List[int], List[float], Dict[int, int]]:
    """
    Build chronological hourly |log return| array.
    For candle open timestamp t, return r(t) = |log(close[t] / close[t - 3600])|,
    which is known once candle t closes at t + 3600.
    """
    ts_list = sorted(closes_by_ts.keys())
    ret_ts: List[int] = []
    rets: List[float] = []
    for i in range(1, len(ts_list)):
        if ts_list[i] - ts_list[i - 1] == 3600:
            c0, c1 = closes_by_ts[ts_list[i - 1]], closes_by_ts[ts_list[i]]
            if c0 > 0 and c1 > 0:
                ret_ts.append(ts_list[i])
                rets.append(compute_abs_log_returns([c0, c1])[0])
    pos = {t: idx for idx, t in enumerate(ret_ts)}
    return ret_ts, rets, pos


def select_lookback_historical(
    returns_by_asset: Dict[str, Tuple[List[int], List[float], Dict[int, int]]],
    max_lookback: int = max(LOOKBACK_CANDIDATES),
) -> int:
    """
    Choose rate_lookback strictly on historical data BEFORE 2026-12-30 00:00 UTC.
    Minimizes out-of-sample Brier score of p_recent(L) on historical hours.
    """
    print("\n=== PART 2A: Historical Lookback Selection (strictly before 2026-12-30 00:00 UTC) ===")
    print("lookback_h\thist_rounds\tp_recent_brier\tconst058_bss_vs_rec\tconst042_bss_vs_rec\tconst058_min_ema\tconst042_min_ema")

    best_L = LOOKBACK_CANDIDATES[0]
    best_brier = float("inf")

    # Build a common list of historical (hour_start_ts, asset) events strictly before DEC30_TS
    # where every candidate lookback has full causal history.
    events: List[Tuple[int, str, bool, float, List[float]]] = []
    for asset in ASSETS:
        ret_ts, rets, pos = returns_by_asset[asset]
        for idx in range(VOL_LOOKBACK_HOURS + max_lookback + HORIZON_GAP_HOURS, len(ret_ts)):
            hour_start = ret_ts[idx]
            if hour_start >= DEC30_TS:
                continue
            # Label for target hour_start uses returns [idx - 168 : idx]
            lbl = volatility_label(rets[idx], rets[idx - VOL_LOOKBACK_HOURS : idx], VOL_LOOKBACK_HOURS)
            if lbl is None:
                continue
            # Cutoff is hour_start - 3600; last closed candle before cutoff has open time hour_start - 2*3600
            # Wait: candle with open time t closes at t + 3600.
            # So at cutoff_ts = hour_start - 3600, the last closed candle has close_ts <= cutoff_ts,
            # i.e. open_ts <= hour_start - 7200 = ret_ts[idx - 2].
            # In template/scoring.py fit_vol_logreg:
            #   for target rets[t], past_at_cutoff = rets[t - lookback - gap : t - gap]
            # where gap = 1, so last included return is rets[t - 2] (open_ts = hour_start - 7200, closes at hour_start - 3600 = cutoff_ts).
            cutoff_end_idx = idx - HORIZON_GAP_HOURS
            past_at_cutoff = rets[:cutoff_end_idx]
            base_p = causal_baseline_prob(past_at_cutoff[-VOL_LOOKBACK_HOURS:], VOL_LOOKBACK_HOURS, HORIZON_GAP_HOURS)
            events.append((hour_start, asset, lbl, base_p, past_at_cutoff))

    events.sort(key=lambda e: (e[0], e[1]))

    for L in LOOKBACK_CANDIDATES:
        brier_sum = 0.0
        bss58_sum = 0.0
        bss42_sum = 0.0
        ema_base = {"const_058": 0.0, "const_042": 0.0}
        ema_05 = {"const_058": 0.0, "const_042": 0.0}
        ema_rec = {"const_058": 0.0, "const_042": 0.0}

        for _, _, outcome, base_p, past_at_cutoff in events:
            p_rec = recent_high_vol_rate(past_at_cutoff, L, VOL_LOOKBACK_HOURS)
            y = 1.0 if outcome else 0.0
            brier_sum += (p_rec - y) ** 2
            s58_rec = brier_skill_score(0.58, outcome, p_rec)
            s42_rec = brier_skill_score(0.42, outcome, p_rec)
            bss58_sum += s58_rec
            bss42_sum += s42_rec

            for name, p_val, s_rec in (("const_058", 0.58, s58_rec), ("const_042", 0.42, s42_rec)):
                s_base = brier_skill_score(p_val, outcome, base_p)
                s_05 = brier_skill_score(p_val, outcome, 0.5)
                ema_base[name] = EMA_ALPHA * s_base + (1 - EMA_ALPHA) * ema_base[name]
                ema_05[name] = EMA_ALPHA * s_05 + (1 - EMA_ALPHA) * ema_05[name]
                ema_rec[name] = EMA_ALPHA * s_rec + (1 - EMA_ALPHA) * ema_rec[name]

        n = len(events)
        mean_brier = brier_sum / n
        min58 = min(ema_base["const_058"], ema_05["const_058"], ema_rec["const_058"])
        min42 = min(ema_base["const_042"], ema_05["const_042"], ema_rec["const_042"])
        print(
            f"{L}h\t\t{n}\t\t{mean_brier:.6f}\t{bss58_sum / n:+.6f}\t\t{bss42_sum / n:+.6f}\t\t"
            f"{min58:+.6f}\t{min42:+.6f}"
        )
        if mean_brier < best_brier:
            best_brier = mean_brier
            best_L = L

    print(f"--> Selected lookback on pre-Dec-30 historical data: L = {best_L}h (lowest Brier = {best_brier:.6f})")
    return best_L


def run_joint_live_replay(
    rows: List[dict],
    returns_by_asset: Optional[Dict[str, Tuple[List[int], List[float], Dict[int, int]]]] = None,
    recent_lookback: Optional[int] = None,
) -> dict:
    hotkeys = [OWNER, "uid1", "fexx", "const_058", "const_042"]
    ema_base = {hk: 0.0 for hk in hotkeys}
    ema_05 = {hk: 0.0 for hk in hotkeys}
    ema_recent = {hk: 0.0 for hk in hotkeys} if recent_lookback is not None else None
    history = {hk: {} for hk in hotkeys}
    answers = {hk: 0 for hk in hotkeys}
    recent_computed = 0

    for row in rows:
        rid = row["round_id"]
        asset = row["asset"].replace("USDT", "")
        hour_start = int(row["hour_start_ts"])
        outcome = bool(row["outcome"])
        baseline = float(row["baseline_prob"])
        actual = row.get("predictions", {})

        preds = {
            OWNER: None,
            "uid1": actual.get(UID1),
            "fexx": actual.get(UID3),
            "const_058": 0.58,
            "const_042": 0.42,
        }

        p_rec = None
        if recent_lookback is not None and returns_by_asset is not None:
            _, rets, pos = returns_by_asset[asset]
            # Last closed candle at cutoff_ts = hour_start - 3600 has open_ts = hour_start - 7200
            last_open_ts = hour_start - (HORIZON_GAP_HOURS + 1) * 3600
            if last_open_ts in pos:
                end_idx = pos[last_open_ts] + 1
                p_rec = recent_high_vol_rate(rets[:end_idx], recent_lookback, VOL_LOOKBACK_HOURS)
                recent_computed += 1
            else:
                p_rec = 0.50

        for hk in hotkeys:
            p = preds[hk]
            if p is not None:
                answers[hk] += 1
            s_base = brier_skill_score(p, outcome, baseline) if p is not None else 0.0
            s_05 = brier_skill_score(p, outcome, 0.5) if p is not None else 0.0
            ema_base[hk] = EMA_ALPHA * s_base + (1 - EMA_ALPHA) * ema_base[hk]
            ema_05[hk] = EMA_ALPHA * s_05 + (1 - EMA_ALPHA) * ema_05[hk]
            if ema_recent is not None:
                s_rec = brier_skill_score(p, outcome, p_rec) if p is not None else 0.0
                ema_recent[hk] = EMA_ALPHA * s_rec + (1 - EMA_ALPHA) * ema_recent[hk]
            if p is not None and hk != OWNER:
                history[hk][rid] = round(float(p), 6)
                if len(history[hk]) > CLUSTER_WINDOW:
                    del history[hk][next(iter(history[hk]))]

    weights, qualified, eff_ema = compute_weights_3bench(ema_base, ema_05, ema_recent, hotkeys, history)
    return {
        "weights": weights,
        "qualified": qualified,
        "eff_ema": eff_ema,
        "ema_base": ema_base,
        "ema_05": ema_05,
        "ema_recent": ema_recent,
        "answers": answers,
        "rounds": len(rows),
        "recent_computed": recent_computed,
    }


def print_replay_table(title: str, res: dict):
    print(f"\n=== {title} ({res['rounds']} aligned post-deploy rounds) ===")
    if res["ema_recent"] is None:
        print("member\t\tweight_share\tqualifies\teff_ema\t\tema_base\tema_0.5\t\tanswers")
        for hk, w in res["weights"].items():
            print(
                f"{hk:10s}\t{w:.6f}\t{str(res['qualified'][hk]):5s}\t\t"
                f"{res['eff_ema'][hk]:+.6f}\t{res['ema_base'][hk]:+.6f}\t{res['ema_05'][hk]:+.6f}\t{res['answers'][hk]}"
            )
    else:
        print(f"(3rd benchmark computed causally from candles on {res['recent_computed']}/{res['rounds']} rounds)")
        print("member\t\tweight_share\tqualifies\teff_ema\t\tema_base\tema_0.5\t\tema_recent\tanswers")
        for hk, w in res["weights"].items():
            print(
                f"{hk:10s}\t{w:.6f}\t{str(res['qualified'][hk]):5s}\t\t"
                f"{res['eff_ema'][hk]:+.6f}\t{res['ema_base'][hk]:+.6f}\t{res['ema_05'][hk]:+.6f}\t"
                f"{res['ema_recent'][hk]:+.6f}\t{res['answers'][hk]}"
            )


def main():
    rows = load_live_records()
    print(
        f"Loaded {len(rows)} aligned post-deploy live rounds "
        f"({datetime.datetime.fromtimestamp(rows[0]['hour_start_ts'], datetime.timezone.utc)} -> "
        f"{datetime.datetime.fromtimestamp(rows[-1]['hour_start_ts'], datetime.timezone.utc)})."
    )

    # Part 1: Joint replay of const_058 + const_042 + uid1 + fexx under current 2-benchmark rules
    res_before = run_joint_live_replay(rows)
    print_replay_table("PART 1: Joint Replay (Current 2-Benchmark Rules)", res_before)

    # Fetch historical + live Coinbase 1h candles (45 days before Dec 30 through end of live log)
    start_fetch = DEC30_TS - 45 * 86400
    end_fetch = int(rows[-1]["hour_start_ts"]) + 3600
    print(f"\nFetching Coinbase 1h candles for BTC/ETH/SOL from {start_fetch} to {end_fetch}...")
    returns_by_asset = {}
    for asset in ASSETS:
        closes = fetch_coinbase_hourly(asset, start_fetch, end_fetch)
        returns_by_asset[asset] = build_returns_index(closes)
        print(f"  {asset}: {len(closes)} hourly candles fetched")

    # Part 2A: Select lookback strictly on historical data before Dec 30
    chosen_L = select_lookback_historical(returns_by_asset)

    # Part 2B: Evaluate chosen lookback on the 249 later live rounds
    res_after = run_joint_live_replay(rows, returns_by_asset=returns_by_asset, recent_lookback=chosen_L)
    print_replay_table(f"PART 2B: Joint Replay WITH 3rd Benchmark (recent_high_vol_rate, L={chosen_L}h)", res_after)


if __name__ == "__main__":
    main()
