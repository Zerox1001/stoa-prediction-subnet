"""
eval_forward.py — One-command reproducible evaluation & LP alert walkthrough for Stoa.

Reads `public_rounds.jsonl` and reports:
  1. Cohort counts (old misaligned, pre-9-feat aligned, post-9-feat diagnostic,
     and the predeclared forward window: 2027-01-03 00:00 UTC <= hour_start < 2027-01-15 00:00 UTC).
  2. Exact reconciliation of any missing UID 1 observations.
  3. Matched-hour Brier loss and paired skill vs. constant 0.50 and vs. validator baseline
     (jointly and per asset), with moving-block bootstrap 95% CIs (block lengths 6h and 12h,
     keeping all 3 assets together per UTC hour).
  4. Offline LP range-review alert walkthrough (fixed threshold P(high_vol) >= 0.55 vs. no-signal),
     explicitly labeled as a decision-trigger usability walkthrough (not an LP PnL claim).

Usage:
    python eval_forward.py
"""

import datetime
import json
import random
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from template.scoring import brier_skill_score

ROOT = Path(__file__).resolve().parent
LOG = ROOT / "public_rounds.jsonl"

DEPLOY_TS = 1798581987  # 2026-12-29 22:06:27 UTC (9-feature OHLCV+weekend deploy)
FORWARD_START_TS = int(datetime.datetime(2027, 1, 3, 0, 0, tzinfo=datetime.timezone.utc).timestamp())
FORWARD_END_TS = int(datetime.datetime(2027, 1, 15, 0, 0, tzinfo=datetime.timezone.utc).timestamp())

UID1 = "5DetueuWWqWcxdyXNzmnQnSM9Qb1ss6NwU7guKh2EUdxKJZg"
UID2 = "5FBo1GUdRsHowYDaHetWNFAXf6YKWouomndPC5mPEQoZqbWt"
UID3 = "5Eh3NLRaMu3mfmD16wE3zAyph79VtWPMeyvWX2dDHrQ14ZkJ"
ASSETS = ("BTCUSDT", "ETHUSDT", "SOLUSDT")


def load_rows() -> List[dict]:
    with LOG.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def block_bootstrap_ci(
    hour_values: List[float],
    block_len: int,
    n_boot: int = 2000,
    seed: int = 42,
) -> Tuple[float, float]:
    """Moving-block bootstrap 95% CI on hourly-aggregated values."""
    n = len(hour_values)
    if n < 2:
        return (float("nan"), float("nan"))
    b = max(1, min(block_len, n))
    rng = random.Random(seed + b)
    n_blocks = (n + b - 1) // b
    means: List[float] = []
    for _ in range(n_boot):
        sample: List[float] = []
        for _ in range(n_blocks):
            start = rng.randrange(0, n - b + 1)
            sample.extend(hour_values[start : start + b])
        sample = sample[:n]
        means.append(sum(sample) / n)
    means.sort()
    lo = means[int(0.025 * n_boot)]
    hi = means[int(0.975 * n_boot)]
    return lo, hi


def evaluate_cohort(title: str, rows: List[dict]):
    print(f"\n=== {title} (rounds={len(rows)}) ===")
    if not rows:
        print("  (No resolved rounds in this window yet.)")
        return

    hours = sorted({int(r["hour_start_ts"]) for r in rows})
    t0 = datetime.datetime.fromtimestamp(hours[0], datetime.timezone.utc).isoformat()
    t1 = datetime.datetime.fromtimestamp(hours[-1], datetime.timezone.utc).isoformat()
    print(f"  UTC hours: {len(hours)} ({t0} -> {t1})")

    # Missing UID 1 reconciliation
    missing = [r for r in rows if UID1 not in r.get("predictions", {})]
    print(f"  UID 1 coverage: {len(rows) - len(missing)}/{len(rows)} ({100.0 * (len(rows) - len(missing)) / len(rows):.1f}%), missing={len(missing)}")
    for r in missing:
        ts = datetime.datetime.fromtimestamp(r["hour_start_ts"], datetime.timezone.utc).isoformat()
        print(f"    missing UID1: round={r['round_id'][:8]} asset={r['asset']} hour={ts}")

    # Live miners + clearly labeled simulated controls
    members: List[Tuple[str, str, Optional[float]]] = [
        ("UID 1 (live 9-feat)", UID1, None),
        ("UID 3 (live Fexx)", UID3, None),
        ("UID 2 (live 0.50)", UID2, None),
        ("sim const_058", "", 0.58),
        ("sim const_042", "", 0.42),
    ]

    print("\n  Joint results (all answered rounds in cohort):")
    print("  member               |   n | Brier   | Skill(base) | Skill(0.5) | 95% CI vs 0.5 (6h blk)  | 95% CI vs 0.5 (12h blk)")
    print("  " + "-" * 116)
    for label, hk, const_p in members:
        by_hour_s05: Dict[int, List[float]] = defaultdict(list)
        briers: List[float] = []
        s_base_all: List[float] = []
        s_05_all: List[float] = []
        for r in rows:
            p = const_p if const_p is not None else r.get("predictions", {}).get(hk)
            if p is None:
                continue
            y = 1.0 if bool(r["outcome"]) else 0.0
            base_p = float(r["baseline_prob"])
            briers.append((p - y) ** 2)
            s_base_all.append(brier_skill_score(p, bool(r["outcome"]), base_p))
            s05 = brier_skill_score(p, bool(r["outcome"]), 0.5)
            s_05_all.append(s05)
            by_hour_s05[int(r["hour_start_ts"])].append(s05)

        if not briers:
            continue
        hour_means = [sum(by_hour_s05[h]) / len(by_hour_s05[h]) for h in sorted(by_hour_s05)]
        ci6 = block_bootstrap_ci(hour_means, block_len=6)
        ci12 = block_bootstrap_ci(hour_means, block_len=12)
        print(
            f"  {label:20s} | {len(briers):3d} | {sum(briers)/len(briers):.5f} | "
            f"{sum(s_base_all)/len(s_base_all):+11.5f} | {sum(s_05_all)/len(s_05_all):+10.5f} | "
            f"[{ci6[0]:+.4f}, {ci6[1]:+.4f}]       | [{ci12[0]:+.4f}, {ci12[1]:+.4f}]"
        )

    # Per-asset breakdown for UID 1 vs 0.50 and baseline
    print("\n  UID 1 per-asset breakdown:")
    print("  asset   |  n | Brier   | Base Brier | Skill(base) | Skill(0.5)")
    print("  " + "-" * 62)
    for asset in ASSETS:
        arows = [r for r in rows if r["asset"] == asset and UID1 in r.get("predictions", {})]
        if not arows:
            continue
        mb = sum((r["predictions"][UID1] - (1.0 if r["outcome"] else 0.0)) ** 2 for r in arows) / len(arows)
        bb = sum((float(r["baseline_prob"]) - (1.0 if r["outcome"] else 0.0)) ** 2 for r in arows) / len(arows)
        sb = sum(brier_skill_score(r["predictions"][UID1], bool(r["outcome"]), float(r["baseline_prob"])) for r in arows) / len(arows)
        s05 = sum(brier_skill_score(r["predictions"][UID1], bool(r["outcome"]), 0.5) for r in arows) / len(arows)
        print(f"  {asset:7s} | {len(arows):2d} | {mb:.5f} |    {bb:.5f} | {sb:+11.5f} | {s05:+10.5f}")


def lp_alert_walkthrough(rows: List[dict], threshold: float = 0.55):
    """
    Offline LP range-review alert walkthrough (usability / decision-trigger test, NOT LP PnL).
    Policy: trigger a range-review alert before hour_start when UID 1 P(high_vol) >= threshold.
    """
    answered = [r for r in rows if UID1 in r.get("predictions", {})]
    if not answered:
        return
    alerts = [r for r in answered if float(r["predictions"][UID1]) >= threshold]
    tp = sum(1 for r in alerts if bool(r["outcome"]))
    total_high = sum(1 for r in answered if bool(r["outcome"]))
    missed_high = total_high - tp
    base_rate = total_high / len(answered)
    precision = tp / len(alerts) if alerts else 0.0
    recall = tp / total_high if total_high else 0.0

    print(f"\n=== LP Range-Review Alert Walkthrough (Offline Usability Test — NOT LP PnL) ===")
    print(f"  Fixed rule: alert before hour_start if UID 1 P(high_vol) >= {threshold:.2f} (vs. no-signal policy)")
    print(f"  Evaluated on {len(answered)} resolved post-deploy rounds (actual high-vol rate: {base_rate:.1%}, {total_high}/{len(answered)})")
    print(f"  Alerts triggered : {len(alerts)}/{len(answered)} ({len(alerts)/len(answered):.1%} of hours)")
    print(f"  High-vol capture : {tp}/{total_high} ({recall:.1%} recall; {missed_high} high-vol hours missed)")
    print(f"  Alert precision  : {tp}/{len(alerts)} ({precision:.1%} vs. {base_rate:.1%} unconditional base rate)")
    print("  Note: Endpoint |log return| > 7d median does not measure intrahour excursions, LP fee income, or net IL.")


def main():
    rows = load_rows()
    old = [r for r in rows if int(r.get("horizon_gap_hours", 0)) == 0]
    pre9 = [r for r in rows if int(r.get("horizon_gap_hours", 0)) == 1 and int(r.get("cutoff_ts", 0)) < DEPLOY_TS]
    post9_diag = [
        r for r in rows
        if int(r.get("horizon_gap_hours", 0)) == 1
        and int(r.get("cutoff_ts", 0)) >= DEPLOY_TS
        and int(r.get("hour_start_ts", 0)) < FORWARD_START_TS
    ]
    forward = [
        r for r in rows
        if int(r.get("horizon_gap_hours", 0)) == 1
        and FORWARD_START_TS <= int(r.get("hour_start_ts", 0)) < FORWARD_END_TS
    ]

    print(f"Stoa Reproducible Evaluation — {LOG.name} ({len(rows)} total resolved rounds)")
    print(f"  Cohort 1 — Old misaligned (horizon_gap_hours=0)             : {len(old)}")
    print(f"  Cohort 2 — Aligned pre-9-feat (cutoff < 2026-12-29 22:06)   : {len(pre9)}")
    print(f"  Cohort 3 — Post-9-feat diagnostic (< 2027-01-03 00:00 UTC)  : {len(post9_diag)}")
    print(f"  Cohort 4 — Predeclared forward (2027-01-03 -> 2027-01-15)   : {len(forward)}")

    evaluate_cohort("Cohort 3: Post-9-Feature Diagnostic Window", post9_diag)
    evaluate_cohort("Cohort 4: Predeclared Frozen Forward Window (2027-01-03 -> 2027-01-15)", forward)
    lp_alert_walkthrough(post9_diag, threshold=0.55)


if __name__ == "__main__":
    main()
