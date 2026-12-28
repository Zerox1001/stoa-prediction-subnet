"""
rebuild_v3_state.py — Rebuild dual EMAs (baseline-relative + 0.5-relative) into validator_state_v3.json.

Reads every resolved round since validator_state_v2.json started (first v2 startup
with WEIGHT_MARGIN=0.004) from `logs/validator.log` and `public_rounds.jsonl`,
counting each round exactly once (preferring exact float predictions from
`public_rounds.jsonl` when available, and deriving exact `score_05` algebraically
for earlier log-only rounds via `score_05 = score_base + (0.25 - (p_base - y)^2) / 0.25`).

Preserves `pending`, `last_round_hour`, and `pred_history` from `validator_state_v2.json`.
"""

import argparse
import json
import re
from template.scoring import EMA_ALPHA, brier_skill_score

RESOLVED_RE = re.compile(
    r"resolved round=([0-9a-f]{8})\s+(\S+)\s+sources=.*?\s+hk=(\S+)\s+"
    r"high_vol=(True|False)\s+p_base=([0-9.]+)\s+score=([+-]?[0-9.]+)\s+ema=([+-]?[0-9.]+)"
)


def load_public_rounds(path: str) -> dict[str, dict]:
    by_prefix = {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                rec = json.loads(line)
                by_prefix[rec["round_id"][:8]] = rec
    except FileNotFoundError:
        pass
    return by_prefix


def rebuild_state(
    v2_state_path: str = "validator_state_v2.json",
    log_path: str = "logs/validator.log",
    rounds_log_path: str = "public_rounds.jsonl",
    out_path: str = "validator_state_v3.json",
) -> dict:
    v2_state = json.load(open(v2_state_path, "r", encoding="utf-8"))
    known_hotkeys = list(v2_state.get("rolling_score", {}).keys())
    prefix_to_hk = {hk[:8]: hk for hk in known_hotkeys}
    public_by_prefix = load_public_rounds(rounds_log_path)

    # Find the exact line where v2 started (first Starting validator with WEIGHT_MARGIN=0.004)
    lines = open(log_path, "r", encoding="utf-8").read().splitlines()
    start_idx = 0
    for idx, ln in enumerate(lines):
        if "Starting validator" in ln and "WEIGHT_MARGIN=0.004" in ln:
            start_idx = idx
            break

    # Collect rounds in chronological order, counting each (round_prefix, hk) once
    seen_pairs = set()
    seen_rounds = []
    seen_round_set = set()
    log_entries = {}  # round_prefix -> list of (hk, high_vol, p_base, score_base)

    for ln in lines[start_idx:]:
        m = RESOLVED_RE.search(ln)
        if not m:
            continue
        rid8, _asset, hk8, hv_s, pb_s, sc_s, _ema_s = m.groups()
        hk = prefix_to_hk.get(hk8, hk8)
        if (rid8, hk) in seen_pairs:
            continue
        seen_pairs.add((rid8, hk))
        if rid8 not in seen_round_set:
            seen_round_set.add(rid8)
            seen_rounds.append(rid8)
        log_entries.setdefault(rid8, []).append((hk, hv_s == "True", float(pb_s), float(sc_s)))

    # Also include any round present in public_rounds.jsonl not yet seen in log
    for rid8 in public_by_prefix:
        if rid8 not in seen_round_set:
            seen_round_set.add(rid8)
            seen_rounds.append(rid8)

    rolling_base = {hk: 0.0 for hk in known_hotkeys}
    rolling_05 = {hk: 0.0 for hk in known_hotkeys}

    for rid8 in seen_rounds:
        pub = public_by_prefix.get(rid8)
        if pub is not None:
            outcome = bool(pub["outcome"])
            p_base = float(pub["baseline_prob"])
            preds = pub.get("predictions", {})
            # Update every active hotkey from log (or known_hotkeys)
            hks_in_round = [e[0] for e in log_entries.get(rid8, [])] or known_hotkeys
            for hk in hks_in_round:
                if hk in preds:
                    s_base = brier_skill_score(float(preds[hk]), outcome, baseline_prob=p_base)
                    s_05 = brier_skill_score(float(preds[hk]), outcome, baseline_prob=0.5)
                else:
                    s_base = 0.0
                    s_05 = 0.0
                rolling_base[hk] = EMA_ALPHA * s_base + (1.0 - EMA_ALPHA) * rolling_base.get(hk, 0.0)
                rolling_05[hk] = EMA_ALPHA * s_05 + (1.0 - EMA_ALPHA) * rolling_05.get(hk, 0.0)
        else:
            for hk, outcome, p_base, s_base in log_entries.get(rid8, []):
                y = 1.0 if outcome else 0.0
                # If owner/unanswered (exact 0.000 score when p_base != 0.5), s_05 is 0.0
                if hk == known_hotkeys[0] and s_base == 0.0:
                    s_05 = 0.0
                else:
                    s_05 = s_base + (0.25 - (p_base - y) ** 2) / 0.25
                rolling_base[hk] = EMA_ALPHA * s_base + (1.0 - EMA_ALPHA) * rolling_base.get(hk, 0.0)
                rolling_05[hk] = EMA_ALPHA * s_05 + (1.0 - EMA_ALPHA) * rolling_05.get(hk, 0.0)

    v3_state = {
        "rolling_score": rolling_base,
        "rolling_score_05": rolling_05,
        "pending": v2_state.get("pending", {}),
        "last_round_hour": v2_state.get("last_round_hour", {}),
        "pred_history": v2_state.get("pred_history", {}),
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(v3_state, f, indent=2)

    return {
        "rounds_replayed": len(seen_rounds),
        "from_public_jsonl": sum(1 for r in seen_rounds if r in public_by_prefix),
        "from_log_only": sum(1 for r in seen_rounds if r not in public_by_prefix),
        "v2_rolling_score": v2_state.get("rolling_score", {}),
        "v3_rolling_score": rolling_base,
        "v3_rolling_score_05": rolling_05,
        "pending_preserved": len(v3_state["pending"]),
    }


def main():
    parser = argparse.ArgumentParser(description="Rebuild dual EMAs into validator_state_v3.json")
    parser.add_argument("--v2", default="validator_state_v2.json")
    parser.add_argument("--log", default="logs/validator.log")
    parser.add_argument("--rounds-log", default="public_rounds.jsonl")
    parser.add_argument("--out", default="validator_state_v3.json")
    args = parser.parse_args()

    res = rebuild_state(args.v2, args.log, args.rounds_log, args.out)
    print(
        f"Replayed {res['rounds_replayed']} unique v2 rounds "
        f"({res['from_public_jsonl']} from public_rounds.jsonl, {res['from_log_only']} from log only); "
        f"preserved {res['pending_preserved']} pending rounds -> {args.out}\n"
    )
    print(f"{'Hotkey':<14} | {'v2 EMA (live)':>14} | {'v3 EMA (rebuilt)':>16} | {'Abs Diff':>10} | {'v3 EMA_05':>12}")
    print("-" * 78)
    for hk, v2_ema in res["v2_rolling_score"].items():
        v3_ema = res["v3_rolling_score"].get(hk, 0.0)
        v3_05 = res["v3_rolling_score_05"].get(hk, 0.0)
        print(f"{hk[:12]:<14} | {v2_ema:>+14.6f} | {v3_ema:>+16.6f} | {abs(v2_ema - v3_ema):>10.6f} | {v3_05:>+12.6f}")


if __name__ == "__main__":
    main()
