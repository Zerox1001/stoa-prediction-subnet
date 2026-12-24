# Pitch — Calibrated Prediction Scoring Subnet

## One-Liner
A Bittensor subnet that rewards **honest, calibrated probability forecasts** using an **unclipped per-round Brier skill score** and multi-feed median ground truth—assigning `0.0` to `0.5` campers, penalizing `always-1`/`always-0` gaming, and locking oracle sources per round.

## Problem
Existing forecasting pools either:
1. Rely on opaque, centralized grading, or
2. Use naive directional/linear confidence scoring (or per-round clipped scores) where miners game the system by claiming extreme confidence or camping at 50/50 for free rewards.

## Solution
- **Strictly Proper Scoring:** Unclipped per-round `brier_skill_score` (`1 - 4(p - y)^2`, range `[-3, 1]`) rewards truthful probabilities and assigns **`0.0`** to uninformative `0.5` campers. Clipping to `max(0, ema)` happens **only when setting weights**.
- **Verifiable Multi-Feed Oracle:** Median of Binance, Coinbase, and Kraken with `sources_used` locked per round—removing single-feed dependency and cross-quote drift.
- **Clean State & Weight Hygiene:** Hotkey-keyed `pending` rounds, `last_round_ts`, and `rolling_score` are persisted to `validator_state.json`, and missing answers score `0.0` so dropouts decay.

## Go-to-Market
1. **Testnet Proof (Now):** Live Testnet NetUID scoring BTC/ETH/SOL across calibrated miners.
2. **Domain Expansion:** Extend `PredictionSynapse` to higher-value targets (volatility spikes, funding-rate flips, DeFi liquidation risk).
3. **Commercialization:** Sell calibrated ensemble probability feeds and miner reliability rankings via API to DeFi protocols and quant teams.
