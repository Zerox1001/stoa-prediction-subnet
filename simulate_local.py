"""
simulate_local.py — Adversarial Local Verification Harness (Baseline-Relative)

Uses the exact `causal_baseline_prob`, `brier_skill_score`, `compute_weights`,
`EMA_ALPHA`, and `WEIGHT_MARGIN` from `template.scoring`.
Tests a calibrated volatility-regime miner against:
  - baseline copier (copies validator's causal_baseline_prob -> exact 0.0)
  - constant 0.50 camper
  - always-1.0 / always-0.0
  - dropout miner (stops answering after round 200)
  - 20 narrow {0.45, 0.55} random miners
  - 10 near-identical copies (+/- 0.005 jitter) of the skilled miner (shows remaining Sybil dilution)
"""

import random
import statistics
from template.scoring import (
    EMA_ALPHA,
    VOL_LOOKBACK_HOURS,
    WEIGHT_MARGIN,
    brier_skill_score,
    causal_baseline_prob,
    compute_weights,
    volatility_label,
)

ROUNDS = 2000


def main():
    rng = random.Random(42)
    miners = (
        ["hk_skilled", "hk_base_copier", "hk_camper_05", "hk_always_1", "hk_always_0", "hk_dropout"]
        + [f"hk_rand_{i:02d}" for i in range(20)]
        + [f"hk_copy_{i:02d}" for i in range(10)]
    )
    rolling = {hk: 0.0 for hk in miners}

    # Seed 168 hourly |log returns| with mild regime + hour-of-day structure
    high_regime = True
    history = []
    for h in range(VOL_LOOKBACK_HOURS):
        if rng.random() < 0.15:
            high_regime = not high_regime
        hod_boost = 0.08 if (h % 24) in (13, 14, 15, 16, 17) else -0.04
        p_hi = max(0.15, min(0.85, (0.68 if high_regime else 0.32) + hod_boost))
        val = rng.uniform(0.012, 0.030) if rng.random() < p_hi else rng.uniform(0.001, 0.009)
        history.append(val)

    skipped = 0
    for r in range(ROUNDS):
        past_168 = history[-VOL_LOOKBACK_HOURS:]
        p_base = causal_baseline_prob(past_168)

        if rng.random() < 0.15:
            high_regime = not high_regime
        hod_boost = 0.08 if ((VOL_LOOKBACK_HOURS + r) % 24) in (13, 14, 15, 16, 17) else -0.04
        true_p = max(0.15, min(0.85, (0.70 if high_regime else 0.30) + hod_boost))

        # Generate next realized |log return| strictly after forecasts are formed
        med = float(statistics.median(past_168))
        if r % 50 == 49:
            next_ret = med  # exact tie
        elif rng.random() < true_p:
            next_ret = med * rng.uniform(1.1, 2.5)
        else:
            next_ret = med * rng.uniform(0.2, 0.9)

        lbl = volatility_label(next_ret, past_168)
        history.append(next_ret)
        if lbl is None:
            skipped += 1
            continue

        preds = {
            "hk_skilled": true_p,
            "hk_base_copier": p_base,
            "hk_camper_05": 0.50,
            "hk_always_1": 1.00,
            "hk_always_0": 0.00,
            "hk_dropout": true_p if r < 200 else None,
        }
        for i in range(20):
            preds[f"hk_rand_{i:02d}"] = rng.choice((0.45, 0.55))
        for i in range(10):
            preds[f"hk_copy_{i:02d}"] = max(0.05, min(0.95, true_p + rng.uniform(-0.005, 0.005)))

        for hk in miners:
            p = preds[hk]
            s = brier_skill_score(p, lbl, baseline_prob=p_base) if p is not None else 0.0
            rolling[hk] = EMA_ALPHA * s + (1.0 - EMA_ALPHA) * rolling[hk]

    weights = dict(zip(miners, compute_weights(rolling, miners, margin=WEIGHT_MARGIN)))
    rand_weight_sum = sum(weights[f"hk_rand_{i:02d}"] for i in range(20))
    copy_weight_sum = sum(weights[f"hk_copy_{i:02d}"] for i in range(10))

    print(
        f"Simulated {ROUNDS} rounds ({skipped} ties skipped, "
        f"EMA_ALPHA={EMA_ALPHA}, WEIGHT_MARGIN={WEIGHT_MARGIN}, baseline=causal_baseline_prob)\n"
    )
    print(f"{'Miner':<20} {'EMA Score':>10} {'Weight':>10}")
    print("-" * 42)
    for hk in ("hk_skilled", "hk_base_copier", "hk_camper_05", "hk_always_1", "hk_always_0", "hk_dropout"):
        print(f"{hk:<20} {rolling[hk]:>10.4f} {weights[hk]:>10.4f}")
    print(f"{'10x copy_skilled':<20} {rolling['hk_copy_00']:>10.4f} {copy_weight_sum:>10.4f}")
    print(f"{'20x rand(0.45/55)':<20} {'(sum)':>10} {rand_weight_sum:>10.4f}")

    assert rolling["hk_base_copier"] == 0.0, "Baseline copier must score exact 0.0!"
    assert weights["hk_base_copier"] == 0.0, "Baseline copier must get 0.0 weight!"
    assert weights["hk_camper_05"] == 0.0, "0.50 camper must get 0.0 weight!"
    assert weights["hk_always_1"] == 0.0, "always-1 must get 0.0 weight!"
    assert weights["hk_always_0"] == 0.0, "always-0 must get 0.0 weight!"
    assert rand_weight_sum < 0.05, "narrow random miners must not capture weight!"
    assert weights["hk_skilled"] > 0.0 and (weights["hk_skilled"] + copy_weight_sum) > 0.95
    print("\nAll baseline-relative checks PASSED (note: 10x Sybil copies still dilute hk_skilled to ~1/11).")


if __name__ == "__main__":
    main()
