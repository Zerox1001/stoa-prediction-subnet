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
- **Public Round Dashboard:** [GitHub Pages](https://zerox1001.github.io/stoa-prediction-subnet/)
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

**Current round record:** `339` public rounds through `2027-01-01 10:00 UTC` (`132` pre-v4 legacy + `207` aligned-cutoff; `30` before and `177` after the 9-feature deploy). Current model: `n=169`, skill `+0.094` vs. baseline (hour-clustered `t=3.08`) and `+0.035` vs. constant `0.5` (`t=1.46`, not significant at 5%). [Live round dashboard](https://zerox1001.github.io/stoa-prediction-subnet/).

**Miner swap status:** Fexx's miner is running on Stoa; our miner on Quench is not running yet.

Earlier `2026-12-31` chain-submission details below are historical and are not a current on-chain weights check.

- **Project Name:** Hourly Volatility-Regime Prediction Subnet
- **Track:** Build a Subnet (Track 1)
- **GitHub Repo:** `https://github.com/Zerox1001/stoa-prediction-subnet`
- **Testnet NetUID:** `794` (Bittensor Testnet; the public log contains 339 resolved rounds through `2027-01-01 10:00 UTC`: 132 pre-v4 legacy + 207 aligned-cutoff rounds, including 30 before and 177 after the 9-feature deploy; 113 per asset, with the only missing hour at `2026-12-29 13:00 UTC`. UID 1 is the 9-feature OHLCV+weekend miner on public axon `142.0.198.228:30808`; UID 2 is our local constant-0.50 control; Fexx's UID 3 miner is running on Stoa, while our miner is not running on Quench yet. Current-model UID 1 (`n=169`) has skill `+0.094` vs. baseline (hour-clustered `t=3.08`) and `+0.035` vs. constant `0.5` (`t=1.46`, not significant at 5%). [Live round dashboard](https://zerox1001.github.io/stoa-prediction-subnet/).
- **Demo Video:** `<PASTE_YOUR_VIDEO_URL>`

### Short Description
A Bittensor v11 (`bittensor==11.3.17`) subnet on **Testnet NetUID `794`** where miners submit calibrated hourly **volatility-regime probabilities** (`prob_high_vol ∈ [0, 1]`) for `BTCUSDT`, `ETHUSDT`, and `SOLUSDT` — predicting whether the next full UTC hour's absolute log return will exceed the prior 7-day (168-hour) median. Scored with an unclipped **dual-EMA strictly proper Brier skill rule** — `score_base = ((p_base - y)^2 - (p - y)^2) / 0.25` and `score_05 = (0.25 - (p - y)^2) / 0.25`, each tracked as an EMA (`EMA_ALPHA = 0.002`) — against a validator-computed causal baseline (`last_hour` + 7-day `hour_of_day`); weight requires `min(ema_base, ema_05) > WEIGHT_MARGIN = 0.004`, so a `0.50` camper earns `0.0` even when the baseline is worse than `0.5`.

### Technical & Incentive Highlights
- **Dual-EMA Baseline-Relative Scoring, UID 0 Burn & Partial Sybil Dedup:** Validator computes `p_base = causal_baseline_prob(past_168)`, tracks both `ema_base` (vs `p_base`) and `ema_05` (vs `0.50`), applies `max(0, min(ema_base, ema_05) - 0.004)` so a `0.50` camper cannot earn weight even when `p_base` has a bad streak, applies prediction-similarity cluster splitting (`CLUSTER_EPS = 0.015`, caught 10 copies up to ±0.02 noise on Period 3, though 8/10 escaped at ±0.05 noise), and **burns 100% weight to owner UID `0`** when no miner exceeds margin (the burn rule applies only when no miner qualifies; it is not currently active: the validator console shows successful `set_weights` submissions on 2026-12-31 at `13:00:39` UTC (`extrinsic 8781476-0007`) and `14:00:39` UTC (`extrinsic 8781776-0006`), and at `14:00` UTC UID 1 was the only miner above the dual-EMA margin, so the submitted weights went to UID 1; the exact on-chain vector has not been re-read from the metagraph).
- **Independent Candle Audit (`public_rounds.jsonl` + `verify.py` + `report.py`) & LP Consumer API (`GET /forecast`):** The current public log has 339 resolved rounds (`132` pre-v4 + `207` aligned, with 177 post-deploy); the latest target hour is `2027-01-01 10:00 UTC`. The current-model UID 1 sample is `n=169`, with skill `+0.094` vs. baseline (hour-clustered `t=3.08`) and `+0.035` vs. `0.5` (`t=1.46`, not significant at 5%). The dashboard shows all record slices and current comparisons. The validator's read-only `GET /forecast` remains internal to the Altare container on port `8090`.
- **Bittensor v11 Native & Public Miner Axon:** FastAPI miners (with 15m metagraph verifier auto-refresh) + `httpx` validator + `bt.http_auth` per-miner signed requests (`receiver_ss58`) + `bt.ServeAxon` (**public miner `142.0.198.228:30808`**, `GET /health` `200 OK`) + persisted `validator_state_v4.json`.
- **Verification & Honest Limitations:** The repository documents 30 unit tests in `tests/test_scoring.py`; they were not rerun for this documentation update. Caveats: one operator runs the validator and UIDs 1/2 locally; Fexx's UID 3 miner is active on Stoa, but our miner is not running on Quench yet; the first 132 records are from the earlier misaligned cutoff; rounds 55-339 use Coinbase/Kraken USD candles because Binance is blocked from Altare's US server; and the current live sample does not establish a significant edge over constant `0.5`. Similarity clustering does not stop all Sybil attacks, and there are no paying LP users yet.
- **Additional simulated reward leaks (not yet rerun):** An independent builder reported that, in a simulation using the old 5-feature model, a constant `0.42` earned `0.35x` an honest miner's reward and a scaled-down baseline formula earned `0.61x`. These findings have not been rerun with the current 9-feature model.

### Go-to-Market (Hypothesis to Validate)
1. **First Customer:** Active **DeFi concentrated-liquidity providers (LPs)** and dynamic-fee hook / vault builders on BTC/ETH/SOL pools (unvalidated hypothesis — zero paying users yet; next step is interviewing 2–3 real LP operators).
2. **First 3 Users:** Direct outreach in DeFi engineering channels offering a free 30-day paper-trading webhook + historical replay against their own pool logs before charging.
3. **Funding Path:** Bittensor emissions incentivize baseline-beating forecasts today; paid API/webhook tiers for LP vaults and risk desks are the long-term sustainability hypothesis once demand is validated.

---

## 2–3 Minute Demo Video Script (Record After v4 Dual-EMA Results)
1. **0:00–0:30 — Problem & Mechanism:** Explain why hourly volatility regimes beat 5-min price direction, and show the dual-EMA formulas (`score_base`, `score_05`) + `min(ema_base, ema_05) > 0.004` in `README.md`.
2. **0:30-1:05 - Backtest & Local Sanity Check:** Run `python -m pytest -v` (`30` tests, including skipped-miner warning cases) and `python simulate_local.py` - show `hk_base_copier = 0.0000`, `hk_camper_05 = 0.0000`, `20x rand < 0.05`, and honestly note the 10× Sybil copy dilution limitation (±0.05 noise escapes).
3. **1:05-2:15 - Live Testnet NetUID `794`:** Show the Altare deployment, UID 1's public axon, Fexx's miner running on Stoa, and our miner not yet running on Quench. Show the 339-round public audit and current-model results (`n=169`: `+0.094` vs. baseline, hour-clustered `t=3.08`; `+0.035` vs. `0.5`, `t=1.46`, not significant).
4. **2:15–2:45 — First Customer & Close:** Summarize the DeFi LP dynamic-fee / range-widening hypothesis, our outreach plan for the first 3 users, and honest next steps (more live rounds, Sybil dedup at ±0.05 noise, public `/forecast` API).
