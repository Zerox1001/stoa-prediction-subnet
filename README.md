# Calibrated Prediction Scoring Subnet (Bittensor Track 1)

A Bittensor subnet where miners compete to submit **calibrated probabilities** (`prob_up ∈ [0.0, 1.0]`) for short-term asset price movements (`BTCUSDT`, `ETHUSDT`, `SOLUSDT`), scored with a **strictly proper Brier skill score** against a **multi-feed median oracle**.

Status: the scoring mechanism works with tests and a simulation. The networking layer uses the pre-v11 Bittensor API and still needs porting to Bittensor 11. Not yet tested on testnet.

## Architecture
```mermaid
flowchart LR
    V["Validator"] -->|"PredictionSynapse (asset, ref_ts, resolve_at)"| M["Miners"]
    M -->|"prob_up in [0, 1]"| V
    V -->|"Fetch once per round"| O["Multi-Feed Median Oracle (Binance / Coinbase / Kraken)"]
    O -->|"True price (ties skipped)"| V
    V -->|"Brier skill score + EMA (hotkey-keyed, persisted)"| W["Normalized On-Chain Weights"]
```

## Incentive Mechanism
- **Task:** Given `asset`, `reference_ts`, and `resolve_at`, miners return `prob_up` (probability that the asset price at `resolve_at` exceeds `reference_ts`).
- **Scoring:** Unclipped per-round Brier skill score vs. a naive 50/50 coin-flip baseline (`Brier = 0.25`):
  ```
  brier = (prob_up - y)^2
  score = 1.0 - brier / 0.25   # range [-3.0, 1.0]; clip max(0.0, ema) ONLY at weight-setting
  ```
  - Always outputting `0.5` yields **`0.0`** (blocks zero-effort emission farming).
  - Always outputting `0.0` or `1.0` without skill is penalized (`-3.0` when wrong) and receives `0.0` weight.
  - Honest, calibrated probabilities strictly maximize expected score.
- **Anti-Gaming & Reliability:**
  - **Multi-feed median pricing** (Binance + Coinbase + Kraken) tracking `sources_used` per round so resolution uses the exact same feeds.
  - **Exact flat-price ties are skipped** so `"up"` gets no free edge.
  - **Long EMA window (`EMA_ALPHA = 0.01`)** + **missing answers scored `0.0`** so dropouts decay instead of freezing old scores.
  - **Per-asset round pacing (`ROUND_INTERVAL_SECONDS = 300`)** prevents overlapping rounds on the same move.
  - **Hotkey-keyed state** (both `pending` and `rolling_score`) persisted to `validator_state.json`.
  - **Known limitation:** at small forecasting edges, no-skill miners can capture most of the weight through luck.
  - **Status:** not yet tested on testnet.

## Files
- `template/protocol.py` — `PredictionSynapse` schema (`prob_up`)
- `neurons/validator.py` — Multi-asset, multi-feed median validator with Brier skill scoring & state persistence
- `neurons/miner.py` — Baseline momentum miner mapping 15m return to calibrated `prob_up`
- `simulate_local.py` — Standalone verification harness (no Bittensor required)
- `tests/test_scoring.py` — Unit tests for scoring, validation, and bounds
- `PITCH.md` — Hackathon pitch summary & go-to-market
- `SETUP_COMMANDS.md` — Testnet deployment & registration commands
- `SUBMISSION_GUIDE.md` — Full hackathon rules, rubric, demo script, and submission text

## Quick Local Check
```bash
python simulate_local.py
pytest
```
