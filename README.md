# Hourly Volatility-Regime Prediction Subnet (Bittensor v11 — Track 1)

A Bittensor v11 (`bittensor==11.3.17`) subnet on **Testnet NetUID `794`** where miners submit **calibrated probabilities** (`prob_high_vol ∈ [0.0, 1.0]`) predicting whether an asset's **next full UTC hour absolute log return** (`BTCUSDT`, `ETHUSDT`, `SOLUSDT`) will exceed the **median of the previous 168 hourly absolute log returns** (past 7 days).

## Architecture
```mermaid
flowchart LR
    V["Validator (httpx + bt.http_auth.sign)"] -->|"PredictionRequest (before hour_start_ts)"| M["Miners (FastAPI + bt.http_auth.verify)"]
    M -->|"prob_high_vol in [0, 1]"| V
    V -->|"Closed 1h candles from same exchanges"| O["Multi-Exchange Oracle (Binance / Coinbase / Kraken)"]
    O -->|"Median |log return| + causal_baseline_prob(past_168)"| V
    V -->|"Baseline-relative Brier + EMA (0.002) + margin (0.004)"| W["Normalized On-Chain Weights (bt.set_weights)"]
```

## Incentive Mechanism (Current `main` Rule)
- **Target (Strictly Causal):** Round is issued **before** `hour_start_ts` begins (one round per asset per UTC hour). Label = `1` if `|log(close[h+1] / close[h])| > median(past 168 hourly |log returns|)`, `0` if below, skipped on exact tie.
- **Same-Exchange Close Consistency:** Only exchanges providing the full consecutive closed hourly series (both closes of every return) participate in the median, preventing USDT/USD quote mismatch.
- **Dual-EMA Strictly Proper Scoring (Blocks `0.50` Camper Even When Baseline Struggles):** The validator computes a simple causal baseline `p_base = causal_baseline_prob(past_168)` from `last_hour > med_7d` and the Laplace-smoothed 7-day same-UTC-hour rate, and maintains **two EMAs per miner**:
  ```
  score_base = ((p_base - y)^2 - (prob_high_vol - y)^2) / 0.25   -> ema_base
  score_05   = (0.25           - (prob_high_vol - y)^2) / 0.25   -> ema_05
  weight_i   = max(0.0, min(ema_base_i, ema_05_i) - 0.004)
  ```
  A miner qualifies **only if both `ema_base > 0.004` and `ema_05 > 0.004`**, using the lower of the two for its weight. When nobody qualifies, 100% weight burns to owner UID `0` and `GET /forecast` returns the validator baseline (`mode="baseline_fallback"`).
- **Anti-Gaming Properties (`EMA_ALPHA = 0.002`, `WEIGHT_MARGIN = 0.004`, `CLUSTER_EPS = 0.015`):**
  - Copying `p_base` earns exact **`0.0`** on `score_base` every round (`0.0%` weight).
  - Always outputting `0.50` earns exact **`0.0`** on `score_05` every round (`0.0%` weight permanently, even if `p_base` has a bad streak).
  - **Untouched Period 3 Dual-EMA Backtest (`N = 2000`, `margin = 0.004`):** `Camper05 Wt` drops from `1.4% → 0.0%`, `20xRand Wt` drops from `5.6% → 0.7%`, and `Skilled Wt` rises from `80.4% → 86.8%` (same `12.5%` zero-weight rate).
  - **UID 0 Burn:** When no non-owner miner exceeds `WEIGHT_MARGIN = 0.004`, 100% weight (`1.0`) is burned to the subnet owner UID (`0` on NetUID `794`) instead of paying noise.
  - **Partial Sybil Cluster Splitting (not a complete Sybil defense):** Positive-weight miners whose rolling predictions (last 50 rounds, ≥10 overlap) match within `CLUSTER_EPS = 0.015` MAD share one cluster credit (`raw_i / |cluster|`). On untouched Period 3 (`N = 2000`, `CLUSTER_EPS = 0.015`), clustering caught 10 copies with up to **±0.02 noise** (`0/10` escaped; `Model A + 10 copies = 29.6%`, `Indep Model B = 61.2%`), **but with ±0.05 noise, 8 of 10 copies escaped** (`Model A + 10 copies = 71.9%`, `Indep Model B = 22.5%`). Honest miners with very similar models could also be grouped (`0/24` falsely grouped on the one pair tested, `min_MAD = 0.0160`).
  - **Independent Auditability:** Every resolved round is appended to `public_rounds.jsonl`; `verify.py` independently recomputes outcomes, `p_base`, and scores from public exchange candles, and `report.py` summarizes skill vs. baseline with sample size `n`.
  - **Consumer API (`GET /forecast`, `GET /health`):** Validator serves the live skill-weighted, Sybil-deduplicated ensemble `P(high_vol)` on `--api-port 8090` for DeFi LP / dynamic-fee consumers.
  - Missing/invalid answers score `0.0` so dropouts decay; per-miner signed requests (`receiver_ss58`) prevent cross-miner replay; miners auto-refresh trusted validator hotkeys from the metagraph every 15 minutes.
- **Strict 3-Period Backtest (Binance public 1h klines, 4,600 bars × 3 assets ≈ 6.3 months; 8,790 OOS rounds):**
  - Period 1 (`1,500h/asset`): fit causal 5-feature logistic regression.
  - Period 2 (`4,395` rounds): select `WEIGHT_MARGIN = 0.004` (lowest random-miner weight at 0% zero-weight).
  - Period 3 (untouched, `4,395` rounds): evaluate **only** `0.004` vs `0.000` against `base_copier`, `const_05`, 20× `{0.45, 0.55}` random miners, and 10× near-identical copies (`±0.005` jitter) of `skilled`.
  - Full OOS mean baseline-relative score: `skilled = +0.02421`, `base_copier = 0.00000`, `const_05 = -0.00659`, `rand_00 = -0.01991`.
  - Untouched Period 3 (`N = 2000`, `margin = 0.004`): `base_copier = 0.0%`, `const_05 = 0.2%`, `20x rand = 1.0%`, `skilled = 8.0%`, `10x copies = 82.5%`, `skilled zero-weight = 12.5%` (vs `0.0%` at `margin = 0.000`).

## Live Testnet Status (NetUID `794`)
- **Chain deployment:** Registered on Bittensor Testnet (`--network test`) at block `8746453`, subnet started, UID 0 validator (`5DtTrn5h...`) holds `validator_permit=True`.
- **Two local miners running on `main` (v3 dual-EMA camper guard + UID 0 burn + Sybil dedup + `GET /forecast` on `:8090`, `--state-file validator_state_v3.json`, started via `start.sh`):**
  - **UID 1 (`miner`, port `8091`):** 5-feature causal logistic regression miner (`5DetueuW...`).
  - **UID 2 (`camper`, port `8092`):** constant `0.50` camper miner (`5FBo1GUd...`).
  - Both miners answer per-hotkey `bt.http_auth` signed requests (`preds=2`), resolve hourly across `('binance', 'coinbase', 'kraken')`, log to `public_rounds.jsonl`, and burn weight to UID `0` on-chain until a miner clears `WEIGHT_MARGIN = 0.004` on **both** `ema_base` and `ema_05`.
- **Camper Incident & Dual-EMA Fix (2026-12-28):** Under the single-EMA baseline-relative v2 rule, when the validator's causal baseline had a bad overnight streak (`Base Brier ~0.271–0.274 > 0.250`), the constant-`0.50` camper (`5FBo1GUd`, UID 2) exceeded `WEIGHT_MARGIN = 0.004` **9 times** in `logs/validator.log` (peaking at `ema = +0.00546`), received on-chain weight submissions at `03:00` and `07:00` (`block_hash=0xf77eea9c4f1501cef353bf3543a54e443e819b640fddb3f7`), and briefly set `GET /forecast` on `BTCUSDT` to `0.5` (`mode="skill_weighted", weighted_miners=1`) before dropping back below `0.004` at `08:00`/`09:00` (returning weights to UID `0` burn). Switching to the **v3 dual-EMA rule** (`min(ema_base, ema_05) > 0.004`) permanently closes this loophole because a constant-`0.50` camper has `score_05 == 0.0` every round.
- **Earlier on-chain weight proof (old v1 scoring rule):** On-chain timelocked commit-reveal weight submission **extrinsic `8750882-0007`** (`weights: {0: {1: 1.0}}` after 42 resolved rounds with 0 errors) came from the **earlier v1 rule** (0.5-relative Brier, `WEIGHT_MARGIN = 0.006`, single local miner), *not* the current v3 rule.

## Known Limitations
- **One operator & local miners:** Validator and both miners run locally under one operator via `--miner-map` (`0` public axons published on NetUID `794` so far; VPS deployment guide is in `OUTREACH_AND_VPS_GUIDE.md`).
- **Small live sample:** Live testnet rounds (42 under old v1; v2 warming up) are far too small to prove statistical skill on their own; empirical skill evidence comes from the 6.3-month / 8,790-round historical backtest (plus 3 early v1 rounds expired when WSL2 suspended).
- **Warm-up time (~30 hours) & short-run noise:** At 3 rounds/hour (`EMA_ALPHA = 0.002`, `WEIGHT_MARGIN = 0.004`), weights need ~90 rounds (**~30 hours**) to appear for a `+0.024` skill miner; while below margin, 100% weight burns to UID `0`. On untouched Period 3, `margin = 0.004` had `25.6%` zero-weight windows at `N = 500` and `12.5%` at `N = 2000`.
- **Sybil attacks are NOT solved:** Prediction-similarity clustering (`CLUSTER_EPS = 0.015`) caught 10 copies with up to **±0.02 noise** on Period 3 (`0/10` escaped), **but with ±0.05 noise, 8 of 10 copies escaped** (`Model A + 10 copies` climbed to `71.9%` while mean skill only dropped from `+0.0290` to `+0.0267`). In addition, honest miners with very similar models could be falsely grouped (tested on one pair only: `0/24` falsely grouped with `min_MAD = 0.0160`, just above `0.015`).

## Files
- `template/scoring.py` — Shared volatility labeling, `causal_baseline_prob`, baseline-relative Brier skill score, 5-feature causal logistic regression, and margin weight calculation
- `template/protocol.py` — Pydantic `PredictionRequest` / `PredictionResponse`
- `neurons/validator.py` — Bittensor v11 `httpx` validator with `bt.http_auth.sign`, hourly pacing, multi-exchange closed-candle oracle, per-hotkey `--miner-map`, and state persistence
- `neurons/miner.py` — Bittensor v11 FastAPI miner using 5-feature causal logistic regression, `bt.http_auth.verify`, and `bt.ServeAxon`
- `neurons/camper_miner.py` — Constant `0.50` camper miner for live adversarial comparison
- `simulate_local.py` — Standalone 2,000-round baseline-relative harness (with baseline copier & 10× Sybil copies)
- `tests/test_scoring.py` — Unit tests (`13/13` passing) importing real code from `template.scoring` and `neurons.validator`
- `start.sh`, `verify.py`, `report.py`, `rebuild_v3_state.py`, `PITCH.md`, `SETUP_COMMANDS.md`, `SUBMISSION_GUIDE.md`, `watch_slot.py`

## Quick Local Check
```bash
python -m pytest -v
python simulate_local.py
```
