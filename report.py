"""
report.py — Performance Report vs. Validator Baseline from `public_rounds.jsonl`

Summarizes each miner's baseline-relative Brier skill, raw Brier vs. baseline
Brier, win rate, standard error / t-statistic, and sample size (`n`).
"""

import argparse
import json
import math
from collections import defaultdict


def load_rounds(path: str) -> list[dict]:
    records = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                records.append(json.loads(line))
    return records


def summarize_rounds(records: list[dict]) -> dict:
    """Compute per-miner and per-asset metrics relative to both validator baseline and constant 0.5."""
    per_miner = defaultdict(lambda: {"scores": [], "scores_05": [], "miner_briers": [], "base_briers": []})
    per_asset = defaultdict(int)

    for rec in records:
        y = 1.0 if rec["outcome"] else 0.0
        p_base = float(rec["baseline_prob"])
        base_brier = (p_base - y) ** 2
        per_asset[rec["asset"]] += 1

        preds = rec.get("predictions", {})
        scores = rec.get("scores", {})
        scores_05 = rec.get("scores_05", {})
        for hk, pred in preds.items():
            p = float(pred)
            m_brier = (p - y) ** 2
            sc = float(scores[hk]) if hk in scores else (base_brier - m_brier) / 0.25
            sc_05 = float(scores_05[hk]) if hk in scores_05 else (0.25 - m_brier) / 0.25
            per_miner[hk]["scores"].append(sc)
            per_miner[hk]["scores_05"].append(sc_05)
            per_miner[hk]["miner_briers"].append(m_brier)
            per_miner[hk]["base_briers"].append(base_brier)

    miners_summary = {}
    for hk, d in sorted(per_miner.items()):
        n = len(d["scores"])
        mean_sc = sum(d["scores"]) / n if n else 0.0
        mean_sc_05 = sum(d["scores_05"]) / n if n else 0.0
        mean_mb = sum(d["miner_briers"]) / n if n else 0.0
        mean_bb = sum(d["base_briers"]) / n if n else 0.0
        if n > 1:
            var = sum((x - mean_sc) ** 2 for x in d["scores"]) / (n - 1)
            std = math.sqrt(var)
            se = std / math.sqrt(n)
            t_stat = mean_sc / se if se > 0 else 0.0
        else:
            std = 0.0
            se = 0.0
            t_stat = 0.0
        beat_rate = sum(1 for x in d["scores"] if x > 0) / n if n else 0.0
        miners_summary[hk] = {
            "n": n,
            "mean_skill": mean_sc,
            "mean_skill_05": mean_sc_05,
            "std": std,
            "se": se,
            "t_stat": t_stat,
            "miner_brier": mean_mb,
            "baseline_brier": mean_bb,
            "beat_baseline_rate": beat_rate,
        }

    return {
        "total_rounds": len(records),
        "by_asset": dict(sorted(per_asset.items())),
        "miners": miners_summary,
    }


def format_report(summary: dict) -> str:
    lines = [
        f"Resolved rounds: {summary['total_rounds']} | By asset: {summary['by_asset']}",
        "",
        f"{'Hotkey':<14} | {'n':>5} | {'Skill(base)':>11} | {'Skill(0.5)':>10} | {'SE':>7} | {'t-stat':>7} | {'Miner Brier':>11} | {'Base Brier':>10} | {'Beat Base':>9}",
        "-" * 105,
    ]
    for hk, m in summary["miners"].items():
        lines.append(
            f"{hk[:12]:<14} | {m['n']:>5} | {m['mean_skill']:>+11.5f} | {m['mean_skill_05']:>+10.5f} | {m['se']:>7.4f} | "
            f"{m['t_stat']:>+7.2f} | {m['miner_brier']:>11.5f} | {m['baseline_brier']:>10.5f} | "
            f"{100.0 * m['beat_baseline_rate']:>8.1f}%"
        )
    if summary["total_rounds"] < 200:
        lines.append(
            f"\nNote: n={summary['total_rounds']} rounds (<200); live sample is too small to establish statistical significance."
        )
    return "\n".join(lines)


# Deployment timestamp of 9-feature OHLCV+weekend miner on Altare (2026-12-29 22:06:27 UTC).
# Rounds with cutoff_ts < this were predicted by the 5-feature close-only miner;
# rounds with cutoff_ts >= this were predicted by the 9-feature OHLCV+weekend miner.
OHLCV_9FEAT_DEPLOY_TS = 1798581987


def format_split_report(records: list[dict], deploy_ts: int = OHLCV_9FEAT_DEPLOY_TS) -> str:
    """Format separate reports for legacy (horizon_gap_hours=0) and aligned (horizon_gap_hours=1)
    rounds, further splitting v4 aligned rounds before vs. after the 9-feature OHLCV deploy."""
    old_recs = [r for r in records if int(r.get("horizon_gap_hours", 0)) == 0]
    v4_recs = [r for r in records if int(r.get("horizon_gap_hours", 0)) == 1]
    v4_pre = [r for r in v4_recs if int(r.get("cutoff_ts", 0)) < deploy_ts]
    v4_post = [r for r in v4_recs if int(r.get("cutoff_ts", 0)) >= deploy_ts]

    sections = []
    if old_recs:
        sections.append("=== OLD ROUNDS (horizon_gap_hours=0 / misaligned pre-v4) ===\n" + format_report(summarize_rounds(old_recs)))
    if v4_pre:
        sections.append(
            f"=== ALIGNED-CUTOFF ROUNDS BEFORE 9-FEAT DEPLOY (horizon_gap_hours=1, cutoff_ts < {deploy_ts}) ===\n"
            + format_report(summarize_rounds(v4_pre))
        )
    if v4_post:
        sections.append(
            f"=== ALIGNED-CUTOFF ROUNDS AFTER 9-FEAT DEPLOY (horizon_gap_hours=1, cutoff_ts >= {deploy_ts}) ===\n"
            + format_report(summarize_rounds(v4_post))
        )
    elif v4_pre:
        sections.append(
            f"=== ALIGNED-CUTOFF ROUNDS AFTER 9-FEAT DEPLOY (horizon_gap_hours=1, cutoff_ts >= {deploy_ts}) ===\n"
            "Resolved rounds: 0 (awaiting first post-deploy resolution)"
        )
    if not sections:
        return format_report(summarize_rounds(records))
    return "\n\n".join(sections)


def main():
    parser = argparse.ArgumentParser(description="Summarize public_rounds.jsonl vs validator baseline")
    parser.add_argument("path", nargs="?", default="public_rounds.jsonl")
    args = parser.parse_args()
    records = load_rounds(args.path)
    print(format_split_report(records))


if __name__ == "__main__":
    main()
