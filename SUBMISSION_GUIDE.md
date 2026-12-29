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
- **Testnet NetUID:** `794` (Bittensor Testnet, registered at block `8746453`, started, UID 0 validator `validator_permit=True`, **138 verified rounds** in `public_rounds.jsonl` — `132` earlier misaligned rounds + `6` new v4 aligned-cutoff rounds — running 24/7 on Altare Dallas with **public miner axon `142.0.198.228:30808`** on UID 1 via `ServeAxon` `8767141-0006` + local `0.50` camper on UID 2 under v4 aligned-cutoff dual-EMA scoring; validator connects to both miners locally via `--miner-map`; earlier on-chain commit-reveal **extrinsic `8750882-0007`** / `weights: {0: {1: 1.0}}` / 42 resolved rounds came from the previous v1 0.5-relative scoring rule)
- **Demo Video:** `<PASTE_YOUR_VIDEO_URL>`

### Short Description
A Bittensor v11 (`bittensor==11.3.17`) subnet on **Testnet NetUID `794`** where miners submit calibrated hourly **volatility-regime probabilities** (`prob_high_vol ∈ [0, 1]`) for `BTCUSDT`, `ETHUSDT`, and `SOLUSDT` — predicting whether the next full UTC hour's absolute log return will exceed the prior 7-day (168-hour) median. Scored with an unclipped **baseline-relative Brier skill score** (`((p_base - y)^2 - (p - y)^2) / 0.25`) against a validator-computed causal baseline (`last_hour` + 7-day `hour_of_day`), with `EMA_ALPHA = 0.002` and `WEIGHT_MARGIN = 0.004`.

### Technical & Incentive Highlights
- **Dual-EMA Baseline-Relative Scoring, UID 0 Burn & Partial Sybil Dedup:** Validator computes `p_base = causal_baseline_prob(past_168)`, tracks both `ema_base` (vs `p_base`) and `ema_05` (vs `0.50`), applies `max(0, min(ema_base, ema_05) - 0.004)` so a `0.50` camper cannot earn weight even when `p_base` has a bad streak, applies prediction-similarity cluster splitting (`CLUSTER_EPS = 0.015`, caught 10 copies up to ±0.02 noise on Period 3, though 8/10 escaped at ±0.05 noise), and **burns 100% weight to owner UID `0`** when no miner exceeds margin (live on-chain: `{0: {0: 1.0}}`, latest commit `extrinsic 8766476-0010`).
- **Independent Candle Audit (`public_rounds.jsonl` + `verify.py` + `report.py`) & LP Consumer API (`GET /forecast`):** Every resolved round is logged to `public_rounds.jsonl` (**`138` rounds**: `132` earlier misaligned pre-v4 rounds + `6` new v4 aligned-cutoff rounds with `cutoff_ts` and `horizon_gap_hours=1`) and independently re-verified from public exchange candles (**`verify.py`: `138/138` verified, `0` failures**). Validator exposes a read-only `GET /forecast` endpoint on port `8090` serving the target-hour cutoff baseline/ensemble `P(high_vol)` (`mode="baseline_fallback"` when no miner qualifies).
- **Bittensor v11 Native & Public Miner Axon:** FastAPI miners (with 15m metagraph verifier auto-refresh) + `httpx` validator + `bt.http_auth` per-miner signed requests (`receiver_ss58`) + `bt.ServeAxon` (**public miner `142.0.198.228:30808`**, `GET /health` `200 OK`) + persisted `validator_state_v4.json`.
- **Verification & Honest Limitations:** `17/17` passing unit tests importing real code (`tests/test_scoring.py`, including post-cutoff leakage and training/live feature-parity tests). Honest caveats: **one operator & local validator-to-miner connection** (UID `1` is publicly reachable at `142.0.198.228:30808`, but our validator in the same container connects to both miners locally via `127.0.0.1` `--miner-map`); **earlier 132 rounds were misaligned** (miners had a `-1h` shifted `hod_rate` while `p_base` used candles up to `hour_start`; fixed in v4); **Kraken/Coinbase data difference** (because the Altare Dallas server hits Binance US `HTTP 451`, rounds `1–54` used `('binance', 'coinbase', 'kraken')` USDT/USD candles while rounds `55+` used `('coinbase', 'kraken')` USD candles and Kraken 719h bars for miner training); **small live sample** (`138` total rounds, only `6` under v4); Sybil copies at ±0.05 noise not solved; and zero paying LP users yet.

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
