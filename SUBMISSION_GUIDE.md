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

- **Project Name:** Hourly Volatility-Regime Prediction Subnet
- **Track:** Build a Subnet (Track 1)
- **GitHub Repo:** `https://github.com/Zerox1001/stoa-prediction-subnet`
- **Testnet NetUID:** `794` (Bittensor Testnet, registered at block `8746453`, started, UID 0 validator `validator_permit=True`, **273 independently re-verified rounds** in `public_rounds.jsonl` — `132` earlier misaligned rounds + `141` v4 aligned-cutoff rounds (`30` pre- and `111` post-9-feature deploy), `2026-12-27 17:00` → `2026-12-31 12:00` UTC, `273/273` verified, `0` failures — running 24/7 on Altare Dallas with **public miner axon `142.0.198.228:30808`** on UID 1 via `ServeAxon` `8767141-0006`, 9-feature OHLCV+weekend model live since `2026-12-29 22:06` UTC + local `0.50` camper on UID 2 + one external swap miner on UID 3 (Fexx, Quench Testnet NetUID `692`) under v4 aligned-cutoff dual-EMA scoring; validator connects to UIDs 1/2 locally via `--miner-map`; validator console shows successful `set_weights` on `2026-12-31` at `13:00:39` UTC (`extrinsic 8781476-0007`) and `14:00:39` UTC (`extrinsic 8781776-0006`, both `success=True`); at `14:00` UTC UID 1 was the only miner above the dual-EMA margin (`ema_base ≈ 0.0202`, `ema_05 ≈ 0.0090`; UID 2 camper `ema_05 = 0.0`, UID 3 `ema_05 < 0`), so the submitted weights went to UID 1 (exact on-chain vector not re-read from the metagraph); earlier on-chain commit-reveal **extrinsic `8750882-0007`** / `weights: {0: {1: 1.0}}` / 42 resolved rounds came from the previous v1 0.5-relative scoring rule)
- **Demo Video:** `<PASTE_YOUR_VIDEO_URL>`

### Short Description
A Bittensor v11 (`bittensor==11.3.17`) subnet on **Testnet NetUID `794`** where miners submit calibrated hourly **volatility-regime probabilities** (`prob_high_vol ∈ [0, 1]`) for `BTCUSDT`, `ETHUSDT`, and `SOLUSDT` — predicting whether the next full UTC hour's absolute log return will exceed the prior 7-day (168-hour) median. Scored with an unclipped **dual-EMA strictly proper Brier skill rule** — `score_base = ((p_base - y)^2 - (p - y)^2) / 0.25` and `score_05 = (0.25 - (p - y)^2) / 0.25`, each tracked as an EMA (`EMA_ALPHA = 0.002`) — against a validator-computed causal baseline (`last_hour` + 7-day `hour_of_day`); weight requires `min(ema_base, ema_05) > WEIGHT_MARGIN = 0.004`, so a `0.50` camper earns `0.0` even when the baseline is worse than `0.5`.

### Technical & Incentive Highlights
- **Dual-EMA Baseline-Relative Scoring, UID 0 Burn & Partial Sybil Dedup:** Validator computes `p_base = causal_baseline_prob(past_168)`, tracks both `ema_base` (vs `p_base`) and `ema_05` (vs `0.50`), applies `max(0, min(ema_base, ema_05) - 0.004)` so a `0.50` camper cannot earn weight even when `p_base` has a bad streak, applies prediction-similarity cluster splitting (`CLUSTER_EPS = 0.015`, caught 10 copies up to ±0.02 noise on Period 3, though 8/10 escaped at ±0.05 noise), and **burns 100% weight to owner UID `0`** when no miner exceeds margin (the burn rule applies only when no miner qualifies; it is not currently active: the validator console shows successful `set_weights` submissions on 2026-12-31 at `13:00:39` UTC (`extrinsic 8781476-0007`) and `14:00:39` UTC (`extrinsic 8781776-0006`), and at `14:00` UTC UID 1 was the only miner above the dual-EMA margin, so the submitted weights went to UID 1; the exact on-chain vector has not been re-read from the metagraph).
- **Independent Candle Audit (`public_rounds.jsonl` + `verify.py` + `report.py`) & LP Consumer API (`GET /forecast`):** Every resolved round is logged to `public_rounds.jsonl` (**`273` rounds**: `132` earlier misaligned pre-v4 rounds + `141` v4 aligned-cutoff rounds with `cutoff_ts` and `horizon_gap_hours=1` — `30` before and `111` after the 9-feature deploy, `91` per asset, only missing hour `2026-12-29 13:00` UTC) and independently re-verified from public exchange candles (**`273/273` verified, `0` failures**). **Latest post-deploy results (`111` rounds, `report.py`):** UID 1 (`n=107`) skill **`+0.09127` vs baseline** (`SE 0.0307`, `t=+2.98`, beat rate `57.9%`) and **`+0.03443` vs constant `0.5`** (`SE 0.0223`, `t=+1.54`), Brier `0.24139` vs baseline `0.26421`; UID 3 Fexx (`n=111`) `+0.01327` vs baseline (`t=+0.42`) and `-0.04085` vs `0.5` (`t=-2.12`); UID 2 camper (`n=111`) `+0.05412` vs baseline (`t=+1.78`) but `0.00000` vs `0.5` (still `0.0` weight). Across all `273` rounds: UID 1 (`n=264`) `+0.05884` vs baseline (`t=+2.54`) and `+0.00496` vs `0.5` (`t=+0.38`); UID 2 (`n=273`) `+0.05031` vs baseline (`t=+2.46`) and `0.00000` vs `0.5`. Validator exposes a read-only `GET /forecast` endpoint on port `8090` serving the target-hour cutoff baseline/ensemble `P(high_vol)` (`mode="baseline_fallback"` when no miner qualifies).
- **Bittensor v11 Native & Public Miner Axon:** FastAPI miners (with 15m metagraph verifier auto-refresh) + `httpx` validator + `bt.http_auth` per-miner signed requests (`receiver_ss58`) + `bt.ServeAxon` (**public miner `142.0.198.228:30808`**, `GET /health` `200 OK`) + persisted `validator_state_v4.json`.
- **Verification & Honest Limitations:** `30` unit tests importing real code (`tests/test_scoring.py`, including skipped-miner warning logs, post-cutoff leakage, and training/live feature-parity tests; the `22`-test scoring/validator subset including the new warning tests passed locally with import stubs, and the full suite requires the `requirements.txt` runtime). Honest caveats: **one operator & local validator-to-miner connection** (UID `1` is publicly reachable at `142.0.198.228:30808`, but our validator in the same container connects to UIDs `1`/`2` locally via `127.0.0.1` `--miner-map`; the only outside participant is UID `3`, Fexx's swap miner — a peer operator, not a customer); **earlier 132 rounds were misaligned** (miners had a `-1h` shifted `hod_rate` while `p_base` used candles up to `hour_start`; fixed in v4); **Kraken/Coinbase data difference** (because the Altare Dallas server hits Binance US `HTTP 451`, rounds `1–54` used `('binance', 'coinbase', 'kraken')` USDT/USD candles while rounds `55–273` used `('coinbase', 'kraken')` USD candles and Kraken 719h bars for miner training); **small live sample and a baseline worse than `0.5`** (`273` total rounds, `141` under v4, `111` post-9-feature deploy; baseline Brier `0.2626` all / `0.2635` post-deploy vs `0.25` for constant `0.5`, which is why the camper beats the baseline by `+0.050`/`+0.054` yet gets `0.0` weight via the dual-EMA guard; UID 1's edge vs `0.5` is `+0.034` (`t=+1.54`) post-deploy and `+0.005` (`t=+0.38`) over all `273` rounds, and UID 1 missed `4` of the `111` post-deploy rounds); Sybil copies at ±0.05 noise not solved; and zero paying LP users yet.

### Go-to-Market (Hypothesis to Validate)
1. **First Customer:** Active **DeFi concentrated-liquidity providers (LPs)** and dynamic-fee hook / vault builders on BTC/ETH/SOL pools (unvalidated hypothesis — zero paying users yet; next step is interviewing 2–3 real LP operators).
2. **First 3 Users:** Direct outreach in DeFi engineering channels offering a free 30-day paper-trading webhook + historical replay against their own pool logs before charging.
3. **Funding Path:** Bittensor emissions incentivize baseline-beating forecasts today; paid API/webhook tiers for LP vaults and risk desks are the long-term sustainability hypothesis once demand is validated.

---

## 2–3 Minute Demo Video Script (Record After v4 Dual-EMA Results)
1. **0:00–0:30 — Problem & Mechanism:** Explain why hourly volatility regimes beat 5-min price direction, and show the dual-EMA formulas (`score_base`, `score_05`) + `min(ema_base, ema_05) > 0.004` in `README.md`.
2. **0:30-1:05 - Backtest & Local Sanity Check:** Run `python -m pytest -v` (`30` tests, including skipped-miner warning cases) and `python simulate_local.py` - show `hk_base_copier = 0.0000`, `hk_camper_05 = 0.0000`, `20x rand < 0.05`, and honestly note the 10× Sybil copy dilution limitation (±0.05 noise escapes).
3. **1:05–2:15 — Live Testnet NetUID `794`:** Show the Altare `stoa-794` deployment (UID 1 9-feature miner on public axon `142.0.198.228:30808`, UID 2 `0.50` camper, UID 3 Fexx's swap miner), the `273`-round `public_rounds.jsonl` audit, `report.py` results vs baseline and vs constant `0.5` (`+0.09127` / `+0.03443` post-deploy, `n=107`), and the camper beating the baseline (`+0.05412`) yet still receiving `0.0` weight.
4. **2:15–2:45 — First Customer & Close:** Summarize the DeFi LP dynamic-fee / range-widening hypothesis, our outreach plan for the first 3 users, and honest next steps (more live rounds, Sybil dedup at ±0.05 noise, public `/forecast` API).
