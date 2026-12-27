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
- [ ] **Demo Video / Live Walkthrough** (2–3 minutes — record after v2 on-chain weights appear)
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
- **Testnet NetUID:** `794` (Bittensor Testnet, registered at block `8746453`, started, UID 0 validator `validator_permit=True`, **two local miners**: UID 1 causal 5-feature logreg + UID 2 `0.50` camper running v2 baseline-relative scoring; earlier on-chain commit-reveal **extrinsic `8750882-0007`** / `weights: {0: {1: 1.0}}` / 42 resolved rounds came from the previous v1 0.5-relative scoring rule)
- **Demo Video:** `<PASTE_YOUR_VIDEO_URL>`

### Short Description
A Bittensor v11 (`bittensor==11.3.17`) subnet on **Testnet NetUID `794`** where miners submit calibrated hourly **volatility-regime probabilities** (`prob_high_vol ∈ [0, 1]`) for `BTCUSDT`, `ETHUSDT`, and `SOLUSDT` — predicting whether the next full UTC hour's absolute log return will exceed the prior 7-day (168-hour) median. Scored with an unclipped **baseline-relative Brier skill score** (`((p_base - y)^2 - (p - y)^2) / 0.25`) against a validator-computed causal baseline (`last_hour` + 7-day `hour_of_day`), with `EMA_ALPHA = 0.002` and `WEIGHT_MARGIN = 0.004`.

### Technical & Incentive Highlights
- **Baseline-Relative Proper Scoring (`WEIGHT_MARGIN = 0.004`):** Validator computes `p_base = causal_baseline_prob(past_168)` and scores `((p_base - y)^2 - (p - y)^2) / 0.25`, applying `max(0, ema - 0.004)` only at weight-setting. Strict 3-period backtest (Binance 1h klines, 4,600 bars × 3 assets, 8,790 OOS rounds): `skilled = +0.02421`, `base_copier = 0.00000`, `const_05 = -0.00659`, `rand = -0.01991`; on untouched Period 3 (`N = 2000`, `margin = 0.004`), `base_copier = 0.0%`, `const_05 = 0.2%`, and `20x {0.45, 0.55}` random miners = `1.0%`.
- **Same-Exchange Closed-Candle Oracle:** Fetches closed 1h candles from Binance, Coinbase, and Kraken and includes only exchanges covering the full 169-hour window so both closes of every hourly return come from the same exchanges.
- **Bittensor v11 Native & Two Local Miners:** FastAPI miners + `httpx` validator + `bt.http_auth` per-miner signed requests (`receiver_ss58`) + `bt.ServeAxon` + `--miner-map` + persisted state (`validator_state_v2.json`). Running UID 1 (5-feature causal logreg) vs UID 2 (`0.50` camper) on NetUID `794`.
- **Verification & Honest Limitations:** Shared `template/scoring.py` imported by validator, miner, `simulate_local.py`, and `tests/test_scoring.py` (`10/10` passing). Honest caveats: **one operator & local miners** (`0` public axons); **small live sample** (42 rounds under earlier v1 scoring + extrinsic `8750882-0007`; v2 currently warming up ~30 hours; 3 early v1 rounds expired when WSL2 slept); short-run variance (`25.6%` zero-weight at 500 rounds, `12.5%` at 2,000 rounds on Period 3); and **Sybil copies are not solved** (10 near-identical copies take `82.5%` on Period 3).

### Go-to-Market (Hypothesis to Validate)
1. **First Customer:** Active **DeFi concentrated-liquidity providers (LPs)** and dynamic-fee hook / vault builders on BTC/ETH/SOL pools (unvalidated hypothesis — zero paying users yet; next step is interviewing 2–3 real LP operators).
2. **First 3 Users:** Direct outreach in DeFi engineering channels offering a free 30-day paper-trading webhook + historical replay against their own pool logs before charging.
3. **Funding Path:** Bittensor emissions incentivize baseline-beating forecasts today; paid API/webhook tiers for LP vaults and risk desks are the long-term sustainability hypothesis once demand is validated.

---

## 2–3 Minute Demo Video Script (Record After v2 Weights Appear)
1. **0:00–0:30 — Problem & Mechanism:** Explain why hourly volatility regimes beat 5-min price direction, and show the baseline-relative Brier formula + `WEIGHT_MARGIN = 0.004` in `README.md`.
2. **0:30–1:05 — Backtest & Local Sanity Check:** Run `python -m pytest -v` (`10 passed`) and `python simulate_local.py` — show `hk_base_copier = 0.0000`, `hk_camper_05 < 0`, `20x rand = 0.0000`, and honestly note the 10× Sybil copy dilution limitation.
3. **1:05–2:15 — Live Testnet NetUID `794`:** Show live `tmux` windows (`miner` UID 1 vs `camper` UID 2 + `validator`), resolved hourly rounds with `p_base`, and the live on-chain `weights` query on Testnet NetUID `794` (noting `8750882-0007` was from v1 and showing the new v2 weights once revealed).
4. **2:15–2:45 — First Customer & Close:** Summarize the DeFi LP dynamic-fee / range-widening hypothesis, our outreach plan for the first 3 users, and honest next steps (forecast-cluster Sybil dedup + public axons).
