"""
simulate_local.py — Adversarial Local Verification Harness (Baseline-Relative + Sybil Cluster Dedup)

Uses the exact `causal_baseline_prob`, `brier_skill_score`, `compute_weights`,
`EMA_ALPHA`, `WEIGHT_MARGIN`, and `CLUSTER_EPS` from `template.scoring`.
Tests TWO independent skilled models (`hk_skilled_A` and `hk_skilled_B`) against:
  - 10 near-identical copies (+/- 0.005 jitter) of `hk_skilled_A`
  - baseline copier (`causal_baseline_prob` -> exact 0.0)
  - constant 0.50 camper, always-1.0, always-0.0, dropout
  - 20 narrow {0.45, 0.55} random miners
"""

import random
import statistics
from template.scoring import (
    CLUSTER_EPS,
    CLUSTER_WINDOW,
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
        ["hk_owner", "hk_skilled_A", "hk_skilled_B", "hk_base_copier", "hk_camper_05", "hk_always_1", "hk_always_0", "hk_dropout"]
        + [f"hk_rand_{i:02d}" for i in range(20)]
        + [f"hk_copyA_{i:02d}" for i in range(10)]
    )
    rolling = {hk: 0.0 for hk in miners}
    pred_hist = {hk: {} for hk in miners}

    high_regime = True
    history = []
    for h in range(VOL_LOOKBACK_HOURS):
        if rng.random() < 0.15:
            high_regime = not high_regime
        hod_boost = 0.08 if (h % 24) in (13, 14, 15, 16, 17) else -0.04
        p_hi = max(0.15, min(0.85, (0.68 if high_regime else 0.32) + hod_boost))
        history.append(rng.uniform(0.012, 0.030) if rng.random() < p_hi else rng.uniform(0.001, 0.009))

    skipped = 0
    for r in range(ROUNDS):
        past_168 = history[-VOL_LOOKBACK_HOURS:]
        p_base = causal_baseline_prob(past_168)

        if rng.random() < 0.15:
            high_regime = not high_regime
        hod_boost = 0.08 if ((VOL_LOOKBACK_HOURS + r) % 24) in (13, 14, 15, 16, 17) else -0.04
        true_p = max(0.15, min(0.85, (0.70 if high_regime else 0.30) + hod_boost))

        med = float(statistics.median(past_168))
        if r % 50 == 49:
            next_ret = med
        elif rng.random() < true_p:
            next_ret = med * rng.uniform(1.1, 2.5)
        else:
            next_ret = med * rng.uniform(0.2, 0.9)

        lbl = volatility_label(next_ret, past_168)
        history.append(next_ret)
        if lbl is None:
            skipped += 1
            continue

        # Model A and Model B are both skilled, but produce distinct calibrated forecasts (MAD ~0.04)
        pA = true_p
        pB = max(0.05, min(0.95, true_p + rng.choice((-0.04, 0.04))))

        preds = {
            "hk_owner": None,
            "hk_skilled_A": pA,
            "hk_skilled_B": pB,
            "hk_base_copier": p_base,
            "hk_camper_05": 0.50,
            "hk_always_1": 1.00,
            "hk_always_0": 0.00,
            "hk_dropout": pA if r < 200 else None,
        }
        for i in range(20):
            preds[f"hk_rand_{i:02d}"] = rng.choice((0.45, 0.55))
        for i in range(10):
            preds[f"hk_copyA_{i:02d}"] = max(0.05, min(0.95, pA + rng.uniform(-0.005, 0.005)))

        rid = f"r{r}"
        for hk in miners:
            p = preds[hk]
            s = brier_skill_score(p, lbl, baseline_prob=p_base) if p is not None else 0.0
            rolling[hk] = EMA_ALPHA * s + (1.0 - EMA_ALPHA) * rolling[hk]
            if p is not None:
                pred_hist[hk][rid] = p
                if len(pred_hist[hk]) > CLUSTER_WINDOW:
                    del pred_hist[hk][next(iter(pred_hist[hk]))]

    weights = dict(
        zip(
            miners,
            compute_weights(
                rolling,
                miners,
                margin=WEIGHT_MARGIN,
                burn_hotkey="hk_owner",
                pred_history=pred_hist,
            ),
        )
    )
    rand_sum = sum(weights[f"hk_rand_{i:02d}"] for i in range(20))
    cluster_A_sum = weights["hk_skilled_A"] + sum(weights[f"hk_copyA_{i:02d}"] for i in range(10))

    print(
        f"Simulated {ROUNDS} rounds ({skipped} ties skipped, EMA_ALPHA={EMA_ALPHA}, "
        f"WEIGHT_MARGIN={WEIGHT_MARGIN}, CLUSTER_EPS={CLUSTER_EPS})\n"
    )
    print(f"{'Miner / Group':<22} {'EMA Score':>10} {'Weight':>10}")
    print("-" * 44)
    print(f"{'hk_skilled_A + 10copy':<22} {rolling['hk_skilled_A']:>10.4f} {cluster_A_sum:>10.4f}")
    print(f"{'hk_skilled_B (indep)':<22} {rolling['hk_skilled_B']:>10.4f} {weights['hk_skilled_B']:>10.4f}")
    for hk in ("hk_base_copier", "hk_camper_05", "hk_always_1", "hk_always_0", "hk_dropout", "hk_owner"):
        print(f"{hk:<22} {rolling[hk]:>10.4f} {weights[hk]:>10.4f}")
    print(f"{'20x rand(0.45/55)':<22} {'(sum)':>10} {rand_sum:>10.4f}")

    assert weights["hk_base_copier"] == 0.0
    assert weights["hk_camper_05"] == 0.0
    assert weights["hk_always_1"] == 0.0
    assert weights["hk_always_0"] == 0.0
    assert rand_sum < 0.05
    assert 0.40 <= weights["hk_skilled_B"] <= 0.60, "Independent Model B must keep ~50% despite 10 clones of Model A!"
    assert 0.40 <= cluster_A_sum <= 0.60, "Model A + 10 clones must NOT exceed ~50%!"
    print("\nAll baseline-relative + Sybil cluster-splitting checks PASSED.")


if __name__ == "__main__":
    main()
