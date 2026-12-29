"""
verify.py — Independent Re-Verifier for `public_rounds.jsonl`

Reads resolved rounds from `public_rounds.jsonl`, fetches public closed 1h
exchange candles independently for each round's `(asset, hour_start_ts, sources)`,
recomputes `outcome`, `baseline_prob`, and every miner's baseline-relative Brier
score using `template.scoring`, and flags any mismatch.
"""

import argparse
import json
import sys
from typing import Callable

from neurons.validator import get_hourly_volatility_series
from template.scoring import (
    VOL_LOOKBACK_HOURS,
    brier_skill_score,
    causal_baseline_prob,
    volatility_label,
)

DEFAULT_TOL = 1e-4


def verify_record(
    record: dict,
    oracle_fn: Callable = get_hourly_volatility_series,
    tol: float = DEFAULT_TOL,
) -> tuple[bool, list[str]]:
    """
    Independently recompute outcome, baseline_prob, and all miner scores for one round.
    Returns (ok, list_of_mismatch_messages).
    """
    errors = []
    asset = record["asset"]
    hour_start = int(record["hour_start_ts"])
    sources = tuple(record.get("sources") or ("binance", "coinbase", "kraken"))
    # Backward-compatible: old records have no horizon_gap_hours (0); new records set horizon_gap_hours=1
    horizon_gap = int(record.get("horizon_gap_hours", 0))

    if horizon_gap > 0:
        next_ret, past_rets, used_sources = oracle_fn(
            asset, hour_start, exchanges=sources, horizon_gap=horizon_gap
        )
    else:
        next_ret, past_rets, used_sources = oracle_fn(asset, hour_start, exchanges=sources)
    if set(used_sources) != set(sources):
        errors.append(f"sources mismatch: recorded={list(sources)} fetched={list(used_sources)}")

    past_label = past_rets[-VOL_LOOKBACK_HOURS:]
    past_cutoff = past_rets[:VOL_LOOKBACK_HOURS]

    expected_outcome = volatility_label(next_ret, past_label)
    if expected_outcome is None:
        errors.append("recomputed outcome is an exact tie (None), expected bool")
        return False, errors

    if bool(record["outcome"]) != expected_outcome:
        errors.append(f"outcome mismatch: recorded={record['outcome']} recomputed={expected_outcome}")

    expected_base = causal_baseline_prob(past_cutoff, horizon_gap=horizon_gap)
    recorded_base = float(record["baseline_prob"])
    if abs(recorded_base - expected_base) > tol:
        errors.append(f"baseline_prob mismatch: recorded={recorded_base:.6f} recomputed={expected_base:.6f}")

    preds = record.get("predictions", {})
    recorded_scores = record.get("scores", {})
    recorded_scores_05 = record.get("scores_05")
    for hk, pred in preds.items():
        expected_score = brier_skill_score(float(pred), expected_outcome, baseline_prob=expected_base)
        if hk not in recorded_scores:
            errors.append(f"missing score for hotkey {hk[:8]}")
        else:
            rec_score = float(recorded_scores[hk])
            if abs(rec_score - expected_score) > tol:
                errors.append(
                    f"score mismatch for {hk[:8]}: recorded={rec_score:.6f} recomputed={expected_score:.6f}"
                )
        if recorded_scores_05 is not None:
            expected_score_05 = brier_skill_score(float(pred), expected_outcome, baseline_prob=0.5)
            if hk not in recorded_scores_05:
                errors.append(f"missing scores_05 for hotkey {hk[:8]}")
            else:
                rec_score_05 = float(recorded_scores_05[hk])
                if abs(rec_score_05 - expected_score_05) > tol:
                    errors.append(
                        f"scores_05 mismatch for {hk[:8]}: recorded={rec_score_05:.6f} recomputed={expected_score_05:.6f}"
                    )

    return len(errors) == 0, errors


def verify_file(
    path: str,
    oracle_fn: Callable = get_hourly_volatility_series,
    tol: float = DEFAULT_TOL,
) -> dict:
    """Verify every JSONL round record in `path`."""
    total = 0
    passed = 0
    failures = []
    with open(path, "r", encoding="utf-8") as f:
        for lineno, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            total += 1
            try:
                rec = json.loads(line)
                ok, errs = verify_record(rec, oracle_fn=oracle_fn, tol=tol)
                if ok:
                    passed += 1
                else:
                    failures.append({"line": lineno, "round_id": rec.get("round_id", "?"), "errors": errs})
            except Exception as e:
                failures.append({"line": lineno, "round_id": "?", "errors": [f"{type(e).__name__}: {e}"]})

    return {"total": total, "passed": passed, "failed": len(failures), "failures": failures}


def main():
    parser = argparse.ArgumentParser(description="Verify public_rounds.jsonl against public exchange candles")
    parser.add_argument("path", nargs="?", default="public_rounds.jsonl")
    parser.add_argument("--tol", type=float, default=DEFAULT_TOL)
    args = parser.parse_args()

    res = verify_file(args.path, tol=args.tol)
    print(f"Verified {res['passed']}/{res['total']} rounds in {args.path} (failed={res['failed']})")
    for fail in res["failures"]:
        print(f"  FAIL line={fail['line']} round={fail['round_id'][:8]}: {'; '.join(fail['errors'])}")
    sys.exit(0 if res["failed"] == 0 and res["total"] > 0 else 1)


if __name__ == "__main__":
    main()
