# 2026 Bittensor Global Hackathon — Rules & Submission Guide

Source: https://www.hackquest.io/hackathons/2026-Bittensor-Global-Hackathon

## Key Dates (UTC+8)
- **Hackathon Window:** Nov 27, 2026 – Jan 19, 2027
- **Submission Deadline:** **Jan 19, 2027, 11:59 PM (UTC+8)**
- **Checkpoint #2 (Working Prototype):** Dec 13 – Dec 25, 2026
- **Phase 4 (Testing & Finalization):** Jan 3 – Jan 18, 2027
- **Reward Announcement:** Jan 23, 2027

## Track 1: Build a Subnet ($11,000 Prize Pool)
- **1st Place:** $7,000 + Bitstarter incubation fast-track
- **2nd Place:** $2,000 + Bitstarter incubation fast-track
- **3rd Place:** $1,000 + Bitstarter incubation fast-track
- **Community Prizes:** 10 × $100

## Official Rules & Eligibility
- Open worldwide to builders **18+** (subject to local laws/sanctions).
- Teams of **1–5 members** (1 team and 1 project per participant).
- Pre-existing projects allowed only if **disclosed** in README and submission form; only new work built during the hackathon is judged.
- Prizes paid in on-chain **USDC** within 30 days of winner announcement (subject to KYC/sanctions verification).

## Required Submission Checklist (Track 1)
- [x] **Project Overview & Track Selection** (`Build a Subnet`)
- [x] **Public GitHub Repository** (`https://github.com/Zerox1001/stoa-prediction-subnet`)
- [ ] **Demo Video / Live Walkthrough** (2–3 minutes)
- [x] **Live Bittensor Testnet Deployment** with **Testnet NetUID `794`** *(Track 1 required)*
- [x] **Short Pitch** (`PITCH.md`)

## Judging Rubric (Track 1)
| Criterion | Weight |
|---|---:|
| Incentive mechanism design | **30%** |
| Technical execution | **25%** |
| Market relevance & commercial potential | **15%** |
| Suitability for Bittensor | **10%** |
| Scalability & economic sustainability | **10%** |
| Go-to-market strategy | **10%** |

**Judges:** Paul Bernheim (Bitstarter), Avraham P (General Tensor), Lindsay Stone (Yuma Group), Oli (Bitts / SN114), Max (Score / SN44), Cameron (Openroboto / SN80).

---

## Your Copy-Paste HackQuest Submission

- **Project Name:** Hourly Volatility-Regime Prediction Subnet
- **Track:** Build a Subnet (Track 1)
- **GitHub Repo:** `https://github.com/Zerox1001/stoa-prediction-subnet`
- **Testnet NetUID:** `794` (Bittensor Testnet, registered at block `8746453`, started, UID 0 validator `validator_permit=True`, UID 1 local causal logreg miner, **42 resolved rounds**, on-chain timelocked commit-reveal **extrinsic `8750882-0007`**, live `weights: {0: {1: 1.0}}`)
- **Demo Video:** `<PASTE_YOUR_VIDEO_URL>`

### Short Description
A Bittensor v11 (`bittensor==11.3.17`) subnet where miners submit calibrated hourly **volatility-regime probabilities** (`prob_high_vol ∈ [0, 1]`) for `BTCUSDT`, `ETHUSDT`, and `SOLUSDT` — predicting whether the next full UTC hour's absolute log return will exceed the median of the past 168 hours. Scored with an **unclipped per-round Brier skill score**, slow EMA (`0.002`), and data-backed weight margin (`0.006`).

### Technical & Incentive Highlights
- **Strictly Proper Scoring & Margin:** Unclipped per-round `score = 1.0 - ((prob_high_vol - y)^2) / 0.25` (range `[-3.0, 1.0]`), with `max(0.0, ema - 0.006)` applied **only at weight-setting** (validated on 6.3 months / 8,718 OOS hourly rounds: 99.5% weight vs. 20 `{0.45, 0.55}` random miners, 82.5% with calibrated cheap baselines, 0.0% zero-weight windows at 2,000 rounds).
- **Same-Exchange Multi-Feed Oracle:** Fetches closed 1h candles from Binance, Coinbase, and Kraken and includes only exchanges covering the entire 169-hour window so both closes of every return come from the same exchanges.
- **Bittensor v11 Native & Anti-Leak State:** FastAPI miner + `httpx` validator + `bt.http_auth` per-miner signed requests (`receiver_ss58`) + `bt.ServeAxon`. Pending rounds, `last_round_hour`, and `rolling_score` are keyed by hotkey, persisted in `validator_state.json`, and missing answers score `0.0`.
- **Verification & Honest Limitations:** Shared `template/scoring.py` imported by validator, miner, `simulate_local.py`, and `tests/test_scoring.py` (9/9 passing). Honest testnet caveats: currently **one local miner**; **42 live rounds is too small to prove statistical skill** (skill evidence is from the 6.3-month / 8,718-round backtest); **`WEIGHT_MARGIN = 0.006` was not separately tested on the untouched Period 3 split**; and **3 rounds expired** when WSL2 suspended before an Ubuntu window was kept open.

### Go-to-Market
1. **Testnet Proof:** Validate live NetUID scoring across BTC/ETH/SOL with multiple miner strategies.
2. **Domain Expansion:** Extend `PredictionSynapse` to higher-value targets (volatility spikes, funding-rate flips, DeFi liquidation risk).
3. **Revenue:** Sell calibrated ensemble probability feeds and miner reliability rankings via API to DeFi protocols and quant desks.

---

## 2–3 Minute Demo Video Script
1. **0:00–0:30 — Problem & Mechanism:** Briefly explain why binary/linear-confidence scoring gets gamed, and show the Brier skill score formula in `README.md`.
2. **0:30–1:00 — Local Sanity Check:** Run `python simulate_local.py` and `pytest` — point out that `hk_camper_05` scores `0.0000` while `hk_honest` dominates weights.
3. **1:00–2:15 — Live Testnet NetUID:** Show your registered **Testnet NetUID**, live validator + miner terminals returning `prob_up`, a round resolving against the multi-feed median price, and on-chain weight updates.
4. **2:15–2:45 — Go-to-Market & Close:** Recap multi-asset expansion, state persistence, and the API path for DeFi/quant consumers.
