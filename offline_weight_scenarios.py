"""Offline adversarial weight scenarios using the current shared scoring code."""

import json
import random
from pathlib import Path

from template.scoring import (
    CLUSTER_EPS,
    CLUSTER_WINDOW,
    EMA_ALPHA,
    WEIGHT_MARGIN,
    brier_skill_score,
    compute_weights,
)


ROOT = Path(__file__).resolve().parent
LOG = ROOT / "public_rounds.jsonl"
DEPLOY_TS = 1798581987
UID1 = "5DetueuWWqWcxdyXNzmnQnSM9Qb1ss6NwU7guKh2EUdxKJZg"
UID3 = "5Eh3NLRaMu3mfmD16wE3zAyph79VtWPMeyvWX2dDHrQ14ZkJ"
OWNER = "owner_burn"


def load_records():
    with LOG.open(encoding="utf-8") as stream:
        rows = [json.loads(line) for line in stream if line.strip()]
    return [
        row for row in rows
        if int(row.get("horizon_gap_hours", 0)) == 1
        and int(row.get("cutoff_ts", 0)) >= DEPLOY_TS
    ]


def run_scenario(rows, label, subject_ids, subject_forecast, late_fraction=0.0, noise=0.0):
    hotkeys = [OWNER, "fexx", *subject_ids]
    ema_base = {hk: 0.0 for hk in hotkeys}
    ema_05 = {hk: 0.0 for hk in hotkeys}
    history = {hk: {} for hk in hotkeys}
    rng = random.Random(770 + len(subject_ids) + int(noise * 1_000_000))
    subject_answers = {hk: 0 for hk in subject_ids}

    for index, row in enumerate(rows):
        rid = row["round_id"]
        outcome = bool(row["outcome"])
        baseline = float(row["baseline_prob"])
        actual = row.get("predictions", {})
        predictions = {"fexx": actual.get(UID3)}

        signal = actual.get(UID1)
        missing_late = late_fraction > 0 and (index % round(1 / late_fraction) == 0)
        for hk in subject_ids:
            p = subject_forecast(row, index, hk, signal, baseline)
            if p is not None and noise:
                p = max(0.0, min(1.0, p + rng.uniform(-noise, noise)))
            if missing_late:
                p = None
            predictions[hk] = p
            if p is not None:
                subject_answers[hk] += 1

        for hk in hotkeys:
            p = predictions.get(hk)
            score_base = brier_skill_score(p, outcome, baseline) if p is not None else 0.0
            score_05 = brier_skill_score(p, outcome, 0.5) if p is not None else 0.0
            ema_base[hk] = EMA_ALPHA * score_base + (1 - EMA_ALPHA) * ema_base[hk]
            ema_05[hk] = EMA_ALPHA * score_05 + (1 - EMA_ALPHA) * ema_05[hk]
            if p is not None and hk != OWNER:
                history[hk][rid] = round(float(p), 6)
                if len(history[hk]) > CLUSTER_WINDOW:
                    del history[hk][next(iter(history[hk]))]

    weights = dict(zip(hotkeys, compute_weights(
        ema_base,
        hotkeys,
        margin=WEIGHT_MARGIN,
        burn_hotkey=OWNER,
        pred_history=history,
        rolling_scores_05=ema_05,
    )))
    qualified = {
        hk: hk != OWNER and min(ema_base[hk], ema_05[hk]) > WEIGHT_MARGIN
        for hk in hotkeys
    }
    return {
        "label": label,
        "weights": weights,
        "ema_base": ema_base,
        "ema_05": ema_05,
        "qualified": qualified,
        "answers": subject_answers,
        "rounds": len(rows),
        "late_fraction": late_fraction,
    }


def uid1_forecast(row, index, hk, signal, baseline):
    return signal


def constant_forecast(value):
    return lambda row, index, hk, signal, baseline: value


def scaled_baseline(row, index, hk, signal, baseline):
    return 0.5 + 0.5 * (baseline - 0.5)


def format_result(result):
    print(f"\n{result['label']} ({result['rounds']} aligned post-deploy rounds)")
    print("member\tweight_share\tqualifies\tema_base\tema_0.5\tanswers")
    for hk, weight in result["weights"].items():
        answers = result["answers"].get(hk, "n/a")
        print(
            f"{hk}\t{weight:.6f}\t{result['qualified'][hk]}\t"
            f"{result['ema_base'][hk]:+.6f}\t{result['ema_05'][hk]:+.6f}\t{answers}"
        )
    subject_weight = sum(result["weights"][hk] for hk in result["answers"])
    print(f"subject_group_total\t{subject_weight:.6f}")
    print(f"owner_burn_share\t{result['weights'][OWNER]:.6f}")


def main():
    rows = load_records()
    print(
        f"Offline replay: {len(rows)} aligned post-deploy rounds; "
        f"EMA_ALPHA={EMA_ALPHA}, WEIGHT_MARGIN={WEIGHT_MARGIN}, CLUSTER_EPS={CLUSTER_EPS}; "
        "EMAs start at zero. A late/missing reply receives score 0 for that round."
    )
    print(
        f"UID 1 present on {sum(UID1 in r.get('predictions', {}) for r in rows)}/{len(rows)} rounds; "
        f"UID 3 present on {sum(UID3 in r.get('predictions', {}) for r in rows)}/{len(rows)} rounds."
    )

    cases = [
        run_scenario(rows, "Recorded UID 1 signal + recorded UID 3 peer", ["signal"], uid1_forecast),
        run_scenario(rows, "Blind constant forecast 0.42", ["const_042"], constant_forecast(0.42)),
        run_scenario(rows, "Blind constant forecast 0.50", ["const_050"], constant_forecast(0.50)),
        run_scenario(rows, "Blind constant forecast 0.58", ["const_058"], constant_forecast(0.58)),
        run_scenario(rows, "Scaled baseline: 0.5 + 0.5*(p_base - 0.5)", ["scaled_base"], scaled_baseline),
    ]

    for count in (1, 5, 10):
        ids = [f"signal_{i+1}" for i in range(count)]
        cases.append(run_scenario(rows, f"One identical signal split across {count} identity/identities", ids, uid1_forecast))

    for count, jitter in ((5, 0.005), (10, 0.03)):
        ids = [f"noisy_{count}_{i+1}" for i in range(count)]
        cases.append(run_scenario(rows, f"{count} signal copies with uniform +/-{jitter:.3f} jitter", ids, uid1_forecast, noise=jitter))

    for late in (0.10, 0.25, 0.50, 1.0):
        cases.append(run_scenario(rows, f"Signal late/missing on {late:.0%} of rounds", ["signal"], uid1_forecast, late_fraction=late))

    for result in cases:
        format_result(result)


if __name__ == "__main__":
    main()
