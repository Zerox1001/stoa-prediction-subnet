# Pitch — Hourly Volatility-Regime Prediction Subnet

## One-Liner
A Bittensor v11 subnet that rewards **honest, calibrated hourly volatility-regime forecasts** (`|log return| > 7-day median`) using an **unclipped per-round Brier skill score**, `EMA_ALPHA = 0.002`, and a data-backed weight margin (`0.006`).

## Why Volatility Regimes (vs. Existing Subnets)
Existing forecasting subnets like **Synth (SN50)** and **Precog (SN55)** focus on price paths and directional price forecasts. Short-term price direction is near a 50/50 coin flip where luck easily swamps skill. **Volatility clustering** is structurally persistent across crypto markets (`+0.0301` out-of-sample Brier skill over 6.3 months of hourly BTC/ETH/SOL data) and directly drives DeFi risk controls (dynamic DEX fees, liquidation buffers, options pricing, and funding-rate hedging).

## Mechanism & Anti-Gaming
- **Strictly Proper Scoring:** Unclipped `score = 1 - 4(p - y)^2` (range `[-3, 1]`). Weight margin `max(0, ema - 0.006)` is applied only at weight-setting.
- **Backed by Real Data (8,718 OOS hourly rounds):** At `alpha = 0.002` and `margin = 0.006` over 2,000 rounds, a causal 4-feature logistic regression takes **99.5%** weight vs. 20 `{0.45, 0.55}` random miners (**82.5%** even when competing against calibrated `last_hour`, `same_hr_yest`, and `hour_of_day` baselines), with **0.0%** zero-weight windows.
- **Same-Exchange Close Consistency:** Both closes of every hourly return come from the same participating exchanges (Binance, Coinbase, Kraken).
- **Bittensor v11 Native:** FastAPI miner + `httpx` validator + `bt.http_auth` per-miner signed requests (`receiver_ss58`) + `bt.ServeAxon` discovery.
- **Warm-Up & Tradeoffs:** Because of the slow EMA (`0.002`) and weight margin (`0.006`), weights need **about 1.5 days of rounds** (~111 rounds at 3 rounds/hour) to appear; while all weights are zero, the validator skips `bt.set_weights`.

## Go-to-Market
1. **Testnet Proof:** Deploy live Testnet NetUID on `bittensor==11.3.17` scoring BTC/ETH/SOL hourly volatility regimes.
2. **Risk Consumers:** Expose calibrated ensemble `P(high_vol)` feeds to DeFi hook/AMM fee controllers, perpetuals risk engines, and quant desks.
3. **Expansion:** Add multi-horizon volatility regimes (1h / 4h / 24h) and on-chain liquidation-cascade probabilities.
