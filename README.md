# Hourly Volatility-Regime Prediction Subnet (Bittensor v11 — Track 1)

A Bittensor v11 (`bittensor==11.3.17`) subnet where miners compete to submit **calibrated probabilities** (`prob_high_vol ∈ [0.0, 1.0]`) predicting whether an asset's **next full UTC hour absolute log return** (`BTCUSDT`, `ETHUSDT`, `SOLUSDT`) will exceed the **median of the previous 168 hourly absolute log returns** (past 7 days).

## Architecture
```mermaid
flowchart LR
    V["Validator (httpx + bt.http_auth.sign)"] -->|"PredictionRequest (before hour_start_ts)"| M["Miners (FastAPI + bt.http_auth.verify)"]
    M -->|"prob_high_vol in [0, 1]"| V
    V -->|"Closed 1h candles from same exchanges"| O["Multi-Exchange Oracle (Binance / Coinbase / Kraken)"]
    O -->|"Median |log return| + causal_baseline_prob(past_168)"| V
    V -->|"Baseline-relative Brier + EMA (0.002) + margin (0.004)"| W["Normalized On-Chain Weights (bt.set_weights)"]
```

## Incentive Mechanism
- **Target (Strictly Causal):** Round is issued **before** `hour_start_ts` begins (one round per asset per UTC hour). Label = `1` if `|log(close[h+1] / close[h])| > median(past 168 hourly |log returns|)`, `0` if below, skipped on exact tie.
- **Same-Exchange Close Consistency:** Only exchanges providing the full consecutive closed hourly series (both closes of every return) participate in the median, preventing USDT/USD quote mismatch.
- **Baseline-Relative Strictly Proper Scoring:** The validator computes a simple causal baseline `p_base = causal_baseline_prob(past_168)` from `last_hour > med_7d` and the Laplace-smoothed 7-day same-UTC-hour rate, then scores every miner relative to it:
  ```
  score = ((p_base - y)^2 - (prob_high_vol - y)^2) / 0.25
  weight_i = max(0.0, ema_i - 0.004)  # margin applied ONLY at weight-setting
  ```
- **Anti-Gaming Properties (`EMA_ALPHA = 0.002`, `WEIGHT_MARGIN = 0.004`):**
  - Copying `p_base` earns exact **`0.0`** every round (`0.0%` weight).
  - Always outputting `0.50` scores negative (`-0.0066` OOS mean) vs. the causal baseline.
  - Always outputting `0.0` or `1.0` without skill gets heavily penalized on misses (`0.0%` weight).
  - Missing/invalid answers score `0.0` so dropouts decay instead of freezing old scores.
  - Per-miner signed requests (`receiver_ss58`) prevent cross-miner replay.
- **Strict 3-Period Backtest (6.3 months real hourly BTC/ETH/SOL, 8,790 OOS rounds):**
  - Fit causal 5-feature logistic regression on Period 1 (`1,500h/asset`), selected `WEIGHT_MARGIN = 0.004` on Period 2 (`4,395` rounds), and evaluated **only** `0.004` vs `0.000` on untouched Period 3 (`4,395` rounds) against `base_copier`, `const_05`, 20× `{0.45, 0.55}` random miners, and 10× near-identical copies (`±0.005` jitter) of the skilled miner:
  - Full OOS mean baseline-relative score: `skilled = +0.02421`, `base_copier = 0.00000`, `const_05 = -0.00659`, `rand = -0.01991`.
  - Untouched Period 3 (`N = 2000`, `margin = 0.004`): `base_copier = 0.0%`, `const_05 = 0.2%`, `20x rand = 1.0%`, `skilled = 8.0%`, `10x copies = 82.5%`, `skilled zero-weight = 12.5%` (vs `0.0%` at `margin = 0.000`).

## Known Limitations & Live Testnet Honesty
- **Warm-up time (~30 hours):** With `EMA_ALPHA = 0.002`, `WEIGHT_MARGIN = 0.004`, and 3 assets × 1 round/hour (72 rounds/day), weights need **about 30 hours of rounds** (~90 rounds for a `+0.024` skill miner) to appear. While every weight is zero, `validator.py` skips calling `bt.set_weights`.
- **More noise in short runs:** Baseline-relative margins are narrower than 0.5-relative margins, creating more noise in short windows. On untouched Period 3 with `margin = 0.004`, the skilled miner hit **`25.6%`** zero-weight windows at `N = 500` (~7 days) and **`12.5%`** at `N = 2000` (~28 days).
- **Sybil copies are not solved:** Because each hotkey is scored independently, **10 near-identical copies (`±0.005` jitter) of the skilled miner capture `82.5%` of total weight** on Period 3, diluting the original miner to `8.0%` (~1/11). Preventing Sybil cloning requires forecast-cluster deduplication or registration-cost deterrence, which is not yet implemented.
- **Live Testnet Status (NetUID `794` — currently running `main` branch):**
  - Registered at block `8746453`, subnet started, UID 0 validator (`5DtTrn5h...`) holds `validator_permit=True`, UID 1 causal logreg miner (`5DetueuW...`) answers signed `bt.http_auth` requests.
  - **42 unique resolved rounds** (`0` errors) across `('binance', 'coinbase', 'kraken')`; on-chain timelocked commit-reveal weight submission succeeded via **extrinsic `8750882-0007`** (`block_hash=0x51aebc2db50653dd6f9922dd6008b66fdb41b9f4d19a5bef83440ffc422286ed`), revealing live on-chain **`weights: {0: {1: 1.0}}`**.
  - **Honest caveats:** 42 live rounds is too small to demonstrate statistical skill on its own; 3 early rounds expired when WSL2 auto-suspended before an interactive Ubuntu window was kept attached.

## Files
- `template/scoring.py` — Shared volatility labeling, `causal_baseline_prob`, baseline-relative Brier skill score, 5-feature causal logistic regression, and margin weight calculation
- `template/protocol.py` — Pydantic `PredictionRequest` / `PredictionResponse`
- `neurons/validator.py` — Bittensor v11 `httpx` validator with `bt.http_auth.sign`, hourly pacing, multi-exchange closed-candle oracle, per-hotkey `--miner-map`, and state persistence
- `neurons/miner.py` — Bittensor v11 FastAPI miner using 5-feature causal logistic regression, `bt.http_auth.verify`, and `bt.ServeAxon`
- `neurons/camper_miner.py` — Baseline `0.50` camper miner for adversarial comparison
- `simulate_local.py` — Standalone 2,000-round adversarial harness (with baseline copier & 10× Sybil copies)
- `tests/test_scoring.py` — Unit tests importing real code from `template.scoring` and `neurons.validator`
- `PITCH.md`, `SETUP_COMMANDS.md`, `SUBMISSION_GUIDE.md`

## Quick Local Check
```bash
python -m pytest
python simulate_local.py
```
