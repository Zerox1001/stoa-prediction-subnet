"""
simulate_local.py — Adversarial Local Verification Harness

Uses the exact `brier_skill_score` from `template.scoring`.
Tests against always-1, always-0, 0.5 camper, dropout, and honest 0.52 miners
with NO outcome peeking.
"""

import random
from template.scoring import brier_skill_score

EMA_ALPHA = 0.01
TRUE_P_UP = 0.65
ROUNDS = 500


def expected_score(guess: float, true_p: float) -> float:
    return (
        true_p * brier_skill_score(guess, True)
        + (1.0 - true_p) * brier_skill_score(guess, False)
    )


def main():
    # Analytical check at the hard 0.52 edge
    e_honest_52 = expected_score(0.52, 0.52)
    e_always_1_52 = expected_score(1.0, 0.52)
    e_always_0_52 = expected_score(0.0, 0.52)
    assert e_honest_52 > 0.0 > e_always_1_52 and e_honest_52 > e_always_0_52
    print(f"Analytical E[score] at P(up)=0.52: honest={e_honest_52:+.4f}, "
          f"always_1={e_always_1_52:+.4f}, always_0={e_always_0_52:+.4f}\n")

    rng = random.Random(42)
    miners = [
        "hk_honest",
        "hk_camper_05",
        "hk_always_1",
        "hk_always_0",
        "hk_dropout",
    ]
    rolling = {hk: 0.0 for hk in miners}

    skipped = 0
    for r in range(ROUNDS):
        if r % 25 == 24:
            skipped += 1
            continue
        went_up = rng.random() < TRUE_P_UP

        # None of these miners see `went_up` before answering
        preds = {
            "hk_honest": TRUE_P_UP,
            "hk_camper_05": 0.50,
            "hk_always_1": 1.00,
            "hk_always_0": 0.00,
            "hk_dropout": TRUE_P_UP if r < 50 else None,  # stops answering after round 50
        }

        for hk in miners:
            p = preds[hk]
            s = brier_skill_score(p, went_up) if p is not None else 0.0
            rolling[hk] = EMA_ALPHA * s + (1.0 - EMA_ALPHA) * rolling[hk]

    weights = {hk: max(0.0, sc) for hk, sc in rolling.items()}
    total = sum(weights.values())

    print(f"Simulated {ROUNDS} rounds (true P(up)={TRUE_P_UP}, {skipped} ties skipped, EMA={EMA_ALPHA})\n")
    print(f"{'Miner':<18} {'EMA Score':>10} {'Weight':>10}")
    print("-" * 40)
    for hk in miners:
        w = weights[hk] / total if total > 0 else 0.0
        print(f"{hk:<18} {rolling[hk]:>10.4f} {w:>10.4f}")

    assert rolling["hk_camper_05"] == 0.0, "0.5 camper must score 0.0!"
    assert rolling["hk_always_1"] < rolling["hk_honest"], "always-1 must NOT beat honest!"
    assert rolling["hk_always_0"] < rolling["hk_honest"], "always-0 must NOT beat honest!"
    assert weights["hk_always_1"] == 0.0, "always-1 must get 0.0 weight!"
    assert weights["hk_always_0"] == 0.0, "always-0 must get 0.0 weight!"
    assert rolling["hk_dropout"] < rolling["hk_honest"], "dropout must decay below honest!"
    print("\nAll strict-properness & adversarial checks PASSED.")


if __name__ == "__main__":
    main()
