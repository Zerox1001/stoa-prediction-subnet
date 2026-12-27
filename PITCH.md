# Pitch — Hourly Volatility-Regime Prediction Subnet

## One-Liner
A Bittensor v11 subnet that rewards **honest, calibrated hourly volatility-regime forecasts** (`|log return| > 7-day median`) using a **baseline-relative unclipped Brier skill score** (`(baseline_brier - miner_brier) / 0.25`), `EMA_ALPHA = 0.002`, and `WEIGHT_MARGIN = 0.004`.

## Why Volatility Regimes (vs. Existing Subnets)
Existing forecasting subnets like **Synth (SN50)** and **Precog (SN55)** focus on price paths and directional price forecasts. Short-term price direction is near a 50/50 coin flip where luck easily swamps skill. **Volatility clustering** is structurally persistent across crypto markets and directly drives DeFi risk controls (dynamic DEX fees, liquidation buffers, options pricing, and funding-rate hedging).

## Mechanism & Anti-Gaming
- **Baseline-Relative Proper Scoring:** The validator computes a causal baseline from `last_hour` and 7-day `hour_of_day` (`causal_baseline_prob(past_168)`). Unclipped `score = ((p_base - y)^2 - (p - y)^2) / 0.25` assigns exact **`0.0`** to baseline copiers and negative scores to `0.50` campers and narrow random guessers. Margin `max(0, ema - 0.004)` is applied only at weight-setting.
- **Strict 3-Period Real-Data Validation (8,790 OOS hourly rounds):** Fit on Period 1, selected `margin = 0.004` on Period 2, evaluated on untouched Period 3 (`N = 2000`): causal 5-feature logistic regression achieves **`+0.02421`** mean baseline-relative skill while `base_copier = 0.0%`, `const_05 = 0.2%`, and `20x {0.45, 0.55}` random miners drop to **`1.0%`** weight.
- **Same-Exchange Close Consistency:** Both closes of every hourly return come from the same participating exchanges (Binance, Coinbase, Kraken).
- **Bittensor v11 Native:** FastAPI miner + `httpx` validator + `bt.http_auth` per-miner signed requests (`receiver_ss58`) + `bt.ServeAxon` discovery.
- **Honest Tradeoffs & Open Risks:**
  - **~30 hours warm-up:** At 3 rounds/hour, reaching `WEIGHT_MARGIN = 0.004` takes ~90 rounds (~30 hours); while all weights are zero, the validator skips `bt.set_weights`.
  - **More noise in short runs:** Narrower baseline-relative margins mean higher variance over short windows (`25.6%` zero-weight windows at 500 rounds and `12.5%` at 2,000 rounds on untouched Period 3).
  - **Sybil copies are not solved:** 10 near-identical copies (`±0.005` jitter) of the skilled miner still take `82.5%` of total weight (diluting the original miner to `8.0%`). Forecast-cluster deduplication is the next planned upgrade.

## Go-to-Market
1. **Testnet Proof:** Live on Testnet NetUID `794` (`bittensor==11.3.17`) scoring BTC/ETH/SOL hourly volatility regimes with verified on-chain timelocked commit-reveal weights (`extrinsic 8750882-0007`).
2. **Risk Consumers:** Expose calibrated ensemble `P(high_vol)` feeds to DeFi hook/AMM fee controllers, perpetuals risk engines, and quant desks.
3. **Expansion:** Add forecast-cluster Sybil deduplication, multi-horizon volatility regimes (1h / 4h / 24h), and on-chain liquidation-cascade probabilities.
