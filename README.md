# Hourly Volatility-Regime Prediction Subnet (Bittensor v11 — Track 1)

A Bittensor v11 (`bittensor==11.3.17`) subnet where miners compete to submit **calibrated probabilities** (`prob_high_vol ∈ [0.0, 1.0]`) predicting whether an asset's **next full UTC hour absolute log return** (`BTCUSDT`, `ETHUSDT`, `SOLUSDT`) will exceed the **median of the previous 168 hourly absolute log returns** (past 7 days).

## Architecture
```mermaid
flowchart LR
    V["Validator (httpx + bt.http_auth.sign)"] -->|"PredictionRequest (before hour_start_ts)"| M["Miners (FastAPI + bt.http_auth.verify)"]
    M -->|"prob_high_vol in [0, 1]"| V
    V -->|"Closed 1h candles from same exchanges"| O["Multi-Exchange Oracle (Binance / Coinbase / Kraken)"]
    O -->|"Median |log return| vs 168h median"| V
    V -->|"Unclipped Brier skill + EMA (0.002) + margin (0.006)"| W["Normalized On-Chain Weights (bt.set_weights)"]
```

## Incentive Mechanism
- **Target (Strictly Causal):** Round is issued **before** `hour_start_ts` begins (one round per asset per UTC hour). Label = `1` if `|log(close[h+1] / close[h])| > median(past 168 hourly |log returns|)`, `0` if below, skipped on exact tie.
- **Same-Exchange Close Consistency:** Only exchanges providing the full consecutive closed hourly series (both closes of every return) participate in the median, preventing USDT/USD quote mismatch.
- **Strictly Proper Scoring:** Unclipped per-round Brier skill score vs. a 50/50 baseline (`Brier = 0.25`):
  ```
  brier = (prob_high_vol - y)^2
  score = 1.0 - brier / 0.25          # range [-3.0, 1.0]
  weight_i = max(0.0, ema_i - 0.006)  # margin applied ONLY at weight-setting
  ```
- **Long EMA Window (`EMA_ALPHA = 0.002`) & Margin (`WEIGHT_MARGIN = 0.006`):**
  - Always outputting `0.5` scores `0.0` (zero weight).
  - Always outputting `0.0` or `1.0` without skill gets `-3.0` on misses (negative EMA → zero weight).
  - Missing/invalid answers score `0.0` so dropouts decay instead of freezing old scores.
  - Per-miner signed requests (`receiver_ss58`) prevent cross-miner replay.
- **Out-of-Sample Backtest (6.3 months real hourly BTC/ETH/SOL, 8,718 OOS rounds):**
  - Causal 4-feature logistic regression (`+0.0301` mean Brier skill) vs. 20 `{0.45, 0.55}` random miners + 3 calibrated cheap baselines (`last_hour`, `same_hr_yest`, `hour_of_day`):
  - At `EMA_ALPHA = 0.002`, `WEIGHT_MARGIN = 0.006`, 2,000 rounds: skilled model captures **99.5%** weight (without cheap baselines) / **82.5%** (with cheap baselines), random miners drop to **0.4–0.5%**, and skilled zero-weight windows drop to **0.0%**.

## Known Limitations & Live Testnet Honesty
- **Warm-up time (~1.5 days):** With `EMA_ALPHA = 0.002`, `WEIGHT_MARGIN = 0.006`, and 3 assets × 1 round/hour (72 rounds/day), weights need **about 1.5 days of rounds** (~111 rounds for a `+0.030` skill miner) to appear. While every weight is zero, `validator.py` skips calling `bt.set_weights`.
- **Warm-up variance & OOS margin drift:** Over shorter windows (500 rounds), `WEIGHT_MARGIN = 0.006` increases zero-weight windows (`20.5%` in backtest). In a strict 3-period split (selecting margin on Period 2 → testing untouched Period 3), only `0.000` and Period 2's chosen `0.008` were evaluated on Period 3 (`0.008` had `8.3%` zero-weight windows at N=2000, `76.4%` skilled weight, `0.1%` random weight). **`WEIGHT_MARGIN = 0.006` itself was not tested on the untouched Period 3 split.**
- **Cheap-baseline share:** Simple calibrated baselines (`last_hour`, `hour_of_day`) have small positive skill (`+0.005` to `+0.008`) and still capture ~17–19% combined weight at 2,000 rounds.
- **Live Testnet Status (NetUID `794`):**
  - Registered at block `8746453`, subnet started, UID 0 validator (`5DtTrn5h...`) holds `validator_permit=True`, UID 1 causal logreg miner (`5DetueuW...`) answers signed `bt.http_auth` requests.
  - **42 unique resolved rounds** (`0` errors) across `('binance', 'coinbase', 'kraken')`; on-chain timelocked commit-reveal weight submission succeeded via **extrinsic `8750882-0007`** (`block_hash=0x51aebc2db50653dd6f9922dd6008b66fdb41b9f4d19a5bef83440ffc422286ed`), revealing live on-chain **`weights: {0: {1: 1.0}}`**.
  - **Honest caveats:** Currently **one local miner** is running; **42 live rounds is too small a sample to demonstrate statistical skill** on its own (skill evidence comes from the 6.3-month / 8,718-round backtest); **3 early rounds expired** (`>60s` past `resolve_at`) when WSL2 auto-suspended before an interactive Ubuntu terminal was kept attached.

## Files
- `template/scoring.py` — Shared volatility labeling, Brier skill score, causal logistic regression, and margin weight calculation
- `template/protocol.py` — Pydantic `PredictionRequest` / `PredictionResponse`
- `neurons/validator.py` — Bittensor v11 `httpx` validator with `bt.http_auth.sign`, hourly pacing, multi-exchange closed-candle oracle, and state persistence
- `neurons/miner.py` — Bittensor v11 FastAPI miner using causal logistic regression, `bt.http_auth.verify`, and `bt.ServeAxon`
- `simulate_local.py` — Standalone 2,000-round adversarial harness
- `tests/test_scoring.py` — Unit tests importing real code from `template.scoring` and `neurons.validator`
- `PITCH.md`, `SETUP_COMMANDS.md`, `SUBMISSION_GUIDE.md`

## Quick Local Check
```bash
python -m pytest
python simulate_local.py
```
