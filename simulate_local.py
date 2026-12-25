"""
simulate_local.py — Adversarial Local Verification Harness

Uses the exact `brier_skill_score`, `compute_weights`, `EMA_ALPHA`, and
`WEIGHT_MARGIN` from `template.scoring`.
Tests a calibrated volatility-regime miner against constant 0.5, always-1,
always-0, dropout, and 20 narrow {0.45, 0.55} random miners with NO outcome peeking.
"""

import random
from template.scoring import EMA_ALPHA, WEIGHT_MARGIN, brier_skill_score, compute_weights

ROUNDS = 2000


def main():
    rng = random.Random(42)
    miners = (
        ["hk_skilled", "hk_camper_05", "hk_always_1", "hk_always_0", "hk_dropout"]
        + [f"hk_rand_{i:02d}" for i in range(20)]
    )
    rolling = {hk: 0.0 for hk in miners}

    # Simulated two-regime volatility process (persistent high/low vol states)
    high_regime = True
    skipped = 0
    for r in range(ROUNDS):
        if r % 50 == 49:
            skipped += 1
            continue
        if rng.random() < 0.15:
            high_regime = not high_regime
        true_p = 0.65 if high_regime else 0.35
        is_high_vol = rng.random() < true_p

        preds = {
            "hk_skilled": true_p,
            "hk_camper_05": 0.50,
            "hk_always_1": 1.00,
            "hk_always_0": 0.00,
            "hk_dropout": true_p if r < 200 else None,
        }
        for i in range(20):
            preds[f"hk_rand_{i:02d}"] = rng.choice((0.45, 0.55))

        for hk in miners:
            p = preds[hk]
            s = brier_skill_score(p, is_high_vol) if p is not None else 0.0
            rolling[hk] = EMA_ALPHA * s + (1.0 - EMA_ALPHA) * rolling[hk]

    weights = dict(zip(miners, compute_weights(rolling, miners, margin=WEIGHT_MARGIN)))
    rand_weight_sum = sum(weights[f"hk_rand_{i:02d}"] for i in range(20))

    print(
        f"Simulated {ROUNDS} rounds ({skipped} ties skipped, "
        f"EMA_ALPHA={EMA_ALPHA}, WEIGHT_MARGIN={WEIGHT_MARGIN})\n"
    )
    print(f"{'Miner':<18} {'EMA Score':>10} {'Weight':>10}")
    print("-" * 40)
    for hk in ("hk_skilled", "hk_camper_05", "hk_always_1", "hk_always_0", "hk_dropout"):
        print(f"{hk:<18} {rolling[hk]:>10.4f} {weights[hk]:>10.4f}")
    print(f"{'20x rand(0.45/55)':<18} {'(sum)':>10} {rand_weight_sum:>10.4f}")

    assert rolling["hk_camper_05"] == 0.0, "0.5 camper must score 0.0!"
    assert weights["hk_always_1"] == 0.0, "always-1 must get 0.0 weight!"
    assert weights["hk_always_0"] == 0.0, "always-0 must get 0.0 weight!"
    assert weights["hk_skilled"] > 0.90, "skilled miner must dominate weight!"
    assert rand_weight_sum < 0.05, "narrow random miners must not capture weight!"
    print("\nAll strict-properness & margin checks PASSED.")


if __name__ == "__main__":
    main()
