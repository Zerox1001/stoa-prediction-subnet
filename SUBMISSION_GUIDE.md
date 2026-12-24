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
- [ ] **Project Overview & Track Selection** (`Build a Subnet`)
- [ ] **Public GitHub Repository** (open-source, setup instructions, technical docs, working prototype)
- [ ] **Demo Video / Live Walkthrough** (2–3 minutes)
- [ ] **Live Bittensor Testnet Deployment** with **Testnet NetUID** *(Track 1 required)*
- [ ] **Short Pitch** (deck or written summary covering go-to-market)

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

- **Project Name:** Calibrated Prediction Scoring Subnet
- **Track:** Build a Subnet (Track 1)
- **GitHub Repo:** `<PASTE_YOUR_PUBLIC_GITHUB_URL>`
- **Testnet NetUID:** `<PASTE_YOUR_TESTNET_NETUID>`
- **Demo Video:** `<PASTE_YOUR_VIDEO_URL>`

### Short Description
A Bittensor subnet where miners submit calibrated probability forecasts (`prob_up ∈ [0, 1]`) across `BTCUSDT`, `ETHUSDT`, and `SOLUSDT`, scored using a **strictly proper Brier skill score** against a **multi-feed median oracle** (Binance, Coinbase, Kraken). Uninformative `0.5` campers score `0.0`, flat-price ties are skipped, and miner state is keyed by hotkey and persisted to disk.

### Technical & Incentive Highlights
- **Strictly Proper Scoring:** Unclipped per-round `score = 1.0 - ((prob_up - y)^2) / 0.25` (range `[-3.0, 1.0]`), clipped to `max(0.0, ema)` **only when setting weights**—eliminates both `always-1`/`always-0` gaming and `0.5` emission farming.
- **Multi-Feed Median Oracle:** Queries Binance, Coinbase, and Kraken and locks `sources_used` per round so resolution never mixes mismatched feeds.
- **Anti-Leak & Dropout-Safe State:** Pending rounds, `last_round_ts`, and EMA rolling scores (`EMA_ALPHA = 0.01`) are keyed by **hotkey**, persisted in `validator_state.json`, and missing answers score `0.0`.
- **Verification:** Shared `template/scoring.py` imported by `validator.py`, `miner.py`, adversarial `simulate_local.py`, and `tests/test_scoring.py`.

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
