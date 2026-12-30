# Hourly Volatility-Regime Prediction Subnet (Bittensor v11 — Track 1)

A Bittensor v11 (`bittensor==11.3.17`) subnet on **Testnet NetUID `794`** where miners submit **calibrated probabilities** (`prob_high_vol ∈ [0.0, 1.0]`) predicting whether an asset's **next full UTC hour absolute log return** (`BTCUSDT`, `ETHUSDT`, `SOLUSDT`) will exceed the **median of the previous 168 hourly absolute log returns** (past 7 days).

## Architecture
```mermaid
flowchart LR
    V["Validator (httpx + bt.http_auth.sign)"] -->|"PredictionRequest (before hour_start_ts)"| M["Miners (FastAPI + bt.http_auth.verify)"]
    M -->|"prob_high_vol in [0, 1]"| V
    V -->|"Closed 1h candles from same exchanges"| O["Multi-Exchange Oracle (Binance / Coinbase / Kraken)"]
    O -->|"Median |log return| + causal_baseline_prob(past_168)"| V
    V -->|"Baseline-relative Brier + EMA (0.002) + margin (0.004)"| W["Normalized On-Chain Weights (bt.set_weights)"]
```

## Incentive Mechanism (Current `main` Rule)
- **Target (Strictly Causal):** Round is issued **before** `hour_start_ts` begins (one round per asset per UTC hour). Label = `1` if `|log(close[h+1] / close[h])| > median(past 168 hourly |log returns|)`, `0` if below, skipped on exact tie.
- **Same-Exchange Close Consistency:** Only exchanges providing the full consecutive closed hourly series (both closes of every return) participate in the median, preventing USDT/USD quote mismatch.
- **Dual-EMA Strictly Proper Scoring (Blocks `0.50` Camper Even When Baseline Struggles):** The validator computes a simple causal baseline `p_base = causal_baseline_prob(past_168)` from `last_hour > med_7d` and the Laplace-smoothed 7-day same-UTC-hour rate, and maintains **two EMAs per miner**:
  ```
  score_base = ((p_base - y)^2 - (prob_high_vol - y)^2) / 0.25   -> ema_base
  score_05   = (0.25           - (prob_high_vol - y)^2) / 0.25   -> ema_05
  weight_i   = max(0.0, min(ema_base_i, ema_05_i) - 0.004)
  ```
  A miner qualifies **only if both `ema_base > 0.004` and `ema_05 > 0.004`**, using the lower of the two for its weight. When nobody qualifies, 100% weight burns to owner UID `0` and `GET /forecast` returns the validator baseline (`mode="baseline_fallback"`).
- **Anti-Gaming Properties (`EMA_ALPHA = 0.002`, `WEIGHT_MARGIN = 0.004`, `CLUSTER_EPS = 0.015`):**
  - Copying `p_base` earns exact **`0.0`** on `score_base` every round (`0.0%` weight).
  - Always outputting `0.50` earns exact **`0.0`** on `score_05` every round (`0.0%` weight permanently, even if `p_base` has a bad streak).
  - **Untouched Period 3 Dual-EMA Backtest (`N = 2000`, `margin = 0.004`):** `Camper05 Wt` drops from `1.4% → 0.0%`, `20xRand Wt` drops from `5.6% → 0.7%`, and `Skilled Wt` rises from `80.4% → 86.8%` (same `12.5%` zero-weight rate).
  - **UID 0 Burn:** When no non-owner miner exceeds `WEIGHT_MARGIN = 0.004`, 100% weight (`1.0`) is burned to the subnet owner UID (`0` on NetUID `794`) instead of paying noise.
  - **Partial Sybil Cluster Splitting (not a complete Sybil defense):** Positive-weight miners whose rolling predictions (last 50 rounds, ≥10 overlap) match within `CLUSTER_EPS = 0.015` MAD share one cluster credit (`raw_i / |cluster|`). On untouched Period 3 (`N = 2000`, `CLUSTER_EPS = 0.015`), clustering caught 10 copies with up to **±0.02 noise** (`0/10` escaped; `Model A + 10 copies = 29.6%`, `Indep Model B = 61.2%`), **but with ±0.05 noise, 8 of 10 copies escaped** (`Model A + 10 copies = 71.9%`, `Indep Model B = 22.5%`). Honest miners with very similar models could also be grouped (`0/24` falsely grouped on the one pair tested, `min_MAD = 0.0160`).
  - **Independent Auditability:** Every resolved round is appended to `public_rounds.jsonl`; `verify.py` independently recomputes outcomes, `p_base`, and scores from public exchange candles, and `report.py` summarizes skill vs. baseline with sample size `n`.
  - **Internal-only API (`GET /forecast`, `GET /health`):** The validator serves the live skill-weighted, Sybil-deduplicated ensemble `P(high_vol)` on `--api-port 8090` **inside the Altare container only**. The panel exposes a single public port (the Bittensor axon), so `/forecast` is not reachable from the internet and there is no live DeFi LP / dynamic-fee consumer wired to it.
  - Missing/invalid answers score `0.0` so dropouts decay; per-miner signed requests (`receiver_ss58`) prevent cross-miner replay; miners auto-refresh trusted validator hotkeys from the metagraph every 15 minutes.
- **Strict 3-Period Backtest (Binance public 1h klines, 4,600 bars × 3 assets ≈ 6.3 months; 8,790 OOS rounds):**
  - Period 1 (`1,500h/asset`): fit causal 5-feature logistic regression.
  - Period 2 (`4,395` rounds): select `WEIGHT_MARGIN = 0.004` (lowest random-miner weight at 0% zero-weight).
  - Period 3 (untouched, `4,395` rounds): evaluate **only** `0.004` vs `0.000` against `base_copier`, `const_05`, 20× `{0.45, 0.55}` random miners, and 10× near-identical copies (`±0.005` jitter) of `skilled`.
  - Full OOS mean baseline-relative score: `skilled = +0.02421`, `base_copier = 0.00000`, `const_05 = -0.00659`, `rand_00 = -0.01991`.
  - Untouched Period 3 (`N = 2000`, `margin = 0.004`): `base_copier = 0.0%`, `const_05 = 0.2%`, `20x rand = 1.0%`, `skilled = 8.0%`, `10x copies = 82.5%`, `skilled zero-weight = 12.5%` (vs `0.0%` at `margin = 0.000`).

## Live Testnet Status (NetUID `794`)
- **Chain deployment:** Registered on Bittensor Testnet (`--network test`) at block `8746453`, subnet started, UID 0 validator (`5DtTrn5h...`) holds `validator_permit=True`.
- **Hosted 24/7 on Altare (`us-dal02`, Dallas) running `main` (v4 single information cutoff `cutoff_ts = hour_start - 3600`, `horizon_gap_hours = 1`, dual-EMA camper guard + UID 0 burn + Sybil dedup + `GET /forecast` on `:8090`, `--state-file validator_state_v4.json`, started via `run_altare.py`):**
  - **UID 1 (`miner`, public axon `142.0.198.228:30808`):** 9-feature causal **OHLCV + weekend** logistic-regression miner (`5DetueuW...`). `neurons/miner.py:extract_ohlcv_features` builds a strictly causal vector from closed hourly bars ending at `cutoff_ts`: `[1.0, log1p(r1), log1p(r6), log1p(r24), log1p(hl1), log1p(hl6), log1p(v1), hod_rate - 0.5, is_weekend - 0.2857]` (`hod_rate` is Laplace-smoothed, `is_weekend = 1.0` for Sat/Sun UTC), fit with L2-regularized logistic regression. Published on-chain via `bt.ServeAxon` (`extrinsic 8767141-0006`, `GET http://142.0.198.228:30808/health` returns `200 OK` over the public internet). This 9-feature miner went live at `OHLCV_9FEAT_DEPLOY_TS = 1798581987` (2026-12-29 22:06 UTC, recorded in `report.py`); **all `156` rounds committed in `public_rounds.jsonl` predate that deploy and were produced by the earlier 5-feature model.**
  - **UID 2 (`camper`, local `127.0.0.1:8092`):** constant `0.50` camper miner (`5FBo1GUd...`) — an adversarial control we run ourselves, not a participant.
  - **UID 3 (one external swap miner, `5Eh3NLRaMu...`, axon `35.196.8.139:8091`, served at block `8772394`):** The subnet has **one** independently operated miner, connected through a reciprocal miner-swap arrangement with another testnet subnet (operator unnamed for now). The live validator queries it over the public internet through its `--miner-map`. **This is a peer-operator arrangement, not a customer relationship**: UID 3 pays nothing for Stoa and consumes no forecast API; its answers land only in the live container's round log — the `156` rounds committed in `public_rounds.jsonl` contain only UIDs 1 and 2.
  - **Local validator-to-miner connection:** Although UID 1 is publicly reachable at `142.0.198.228:30808` for external validators, our own validator runs in the same container and reaches UIDs `1` and `2` locally via `--miner-map` (`127.0.0.1:30808` and `127.0.0.1:8092`); only UID `3` is queried over the public internet.
  - **Audited live rounds (`156` resolved rounds in `public_rounds.jsonl`, `2026-12-27 17:00` → `2026-12-29 21:00` UTC — `verify.py`: `156/156` verified, `failed=0`):**
    - **Rounds `1–132` (earlier misaligned version, `horizon_gap_hours` absent / `0`):** Collected before the single-cutoff fix (including the earlier 126-round snapshot), when miners were queried 1h early (`cutoff = hour_start - 3600`) with a `-1h` shifted `hod_rate` while `p_base` used candles up to `hour_start`.
    - **Rounds `133–156` (new v4 aligned-cutoff version, `horizon_gap_hours = 1`, `cutoff_ts = hour_start - 3600`):** `24` resolved rounds under the aligned cutoff (`3` boot rounds with `preds=1` + `21` full `preds=2` rounds; `8` per asset). Current on-chain weights still burn 100% to UID `0` (`{0: {0: 1.0}}`, re-read from the testnet metagraph on 2026-12-30) while `validator_state_v4.json` warms up.
- **Kraken/Coinbase Data Difference (US Server):** Because Altare's Dallas server receives `HTTP 451` (US geo-block) from `api.binance.com`, rounds `1–54` (run locally) resolved using `('binance', 'coinbase', 'kraken')` with the miner trained on Binance 1,000h USDT candles, whereas rounds `55–156` (run on Altare US) resolved using **`('coinbase', 'kraken')`** USD candles with the miner falling back to **Kraken (`719` closed 1h USD bars)** / Coinbase (`598` bars). Three transition rounds at `2026-12-28 13:00` (`3dfc39ca`, `e7212ab3`, `a375a4c8`, prior to adding the Kraken/Coinbase fallback) fell back to `0.5000`.
- **Camper Incident & Dual-EMA Fix (2026-12-28):** Under the single-EMA baseline-relative v2 rule, when the validator's causal baseline had a bad overnight streak (`Base Brier ~0.271–0.274 > 0.250`), the constant-`0.50` camper (`5FBo1GUd`, UID 2) exceeded `WEIGHT_MARGIN = 0.004` **9 times** in `logs/validator.log` (peaking at `ema = +0.00546`), received on-chain weight submissions at `03:00` and `07:00` (`block_hash=0xf77eea9c4f1501cef353bf3543a54e443e819b640fddb3f7`), and briefly set `GET /forecast` on `BTCUSDT` to `0.5` (`mode="skill_weighted", weighted_miners=1`) before dropping back below `0.004` at `08:00`/`09:00` (returning weights to UID `0` burn). Switching to the **v3 dual-EMA rule** (`min(ema_base, ema_05) > 0.004`) permanently closes this loophole because a constant-`0.50` camper has `score_05 == 0.0` every round (and has already blocked the camper live on-chain even at `ema_base = +0.01368`).
- **Earlier on-chain weight proof (old v1 scoring rule):** On-chain timelocked commit-reveal weight submission **extrinsic `8750882-0007`** (`weights: {0: {1: 1.0}}` after 42 resolved rounds with 0 errors) came from the **earlier v1 rule** (0.5-relative Brier, `WEIGHT_MARGIN = 0.006`, single local miner), *not* the current v3 rule.

## Known Limitations
- **One operator & local validator-to-miner routing:** Validator and UIDs `1`/`2` run under one operator inside a single Altare container; UID `1` publishes a public axon (`142.0.198.228:30808`), **but the validator connects to both miners locally via `127.0.0.1` (`--miner-map`)**. The only outside participant is UID `3`, one external swap miner run by another operator (unnamed for now) under a reciprocal miner-swap arrangement — a mining peer, **not a customer or forecast-API consumer**. So decentralization is still `1` third-party miner against `2` self-run ones.
- **Small live sample & exchange-source shift:** Live testnet rounds (`156` resolved rounds committed in `public_rounds.jsonl`, all re-verified by `verify.py` with `failed=0`; the `42` earlier v1-rule rounds and the current live container total are **not** in this committed copy) are still `<200` and too small to prove statistical skill on their own; the live sample is still negative — on the `24` aligned-cutoff rounds, `report.py` gives `5DetueuWWqWc` skill-vs-baseline `-0.09341` with `t = -1.39` over `n = 21` answered rounds, and `0` rounds scored after the 9-feature deploy, so all headline alpha comes from the 6.3-month / 8,790-round historical backtest, not from testnet. Rounds `55–156` also use `('coinbase', 'kraken')` USD candles rather than Binance USDT due to US `HTTP 451`.
- **Warm-up time (~30 hours) & short-run noise:** At 3 rounds/hour (`EMA_ALPHA = 0.002`, `WEIGHT_MARGIN = 0.004`), weights need ~90 rounds (**~30 hours**) to appear for a `+0.024` skill miner; while below margin, 100% weight burns to UID `0`. On untouched Period 3, `margin = 0.004` had `25.6%` zero-weight windows at `N = 500` and `12.5%` at `N = 2000`.
- **Sybil attacks are NOT solved:** Prediction-similarity clustering (`CLUSTER_EPS = 0.015`) caught 10 copies with up to **±0.02 noise** on Period 3 (`0/10` escaped), **but with ±0.05 noise, 8 of 10 copies escaped** (`Model A + 10 copies` climbed to `71.9%` while mean skill only dropped from `+0.0290` to `+0.0267`). In addition, honest miners with very similar models could be falsely grouped (tested on one pair only: `0/24` falsely grouped with `min_MAD = 0.0160`, just above `0.015`).

## Files
- `template/scoring.py` — Shared volatility labeling, `causal_baseline_prob`, baseline-relative Brier skill score, the 5-feature `|log return|` logistic regression used by the **backtest** (`extract_vol_features`; the live default miner uses the 9-feature OHLCV+weekend vector in `neurons/miner.py`), and margin weight calculation
- `template/protocol.py` — Pydantic `PredictionRequest` / `PredictionResponse`
- `neurons/validator.py` — Bittensor v11 `httpx` validator with `bt.http_auth.sign`, hourly pacing, multi-exchange closed-candle oracle, per-hotkey `--miner-map`, and state persistence
- `neurons/miner.py` — Bittensor v11 FastAPI miner using **9-feature causal OHLCV + weekend** logistic regression (`extract_ohlcv_features`), `bt.http_auth.verify`, and `bt.ServeAxon`
- `neurons/camper_miner.py` — Constant `0.50` camper miner for live adversarial comparison
- `simulate_local.py` — Standalone 2,000-round baseline-relative harness (with baseline copier & 10× Sybil copies)
- `tests/test_scoring.py` — Unit tests (`27/27` passing) importing real code from `template.scoring`, `neurons.miner`, `neurons.validator`, and `verify.py`, including the round-lifecycle cases (slow miner, late answer, late resolution, oversized response)
- `start.sh`, `verify.py`, `report.py`, `rebuild_v3_state.py`, `PITCH.md`, `SETUP_COMMANDS.md`, `SUBMISSION_GUIDE.md`, `watch_slot.py`

## Quick Local Check
```bash
python -m pytest -v
python simulate_local.py
```

## Join NetUID `794` as an External Miner (2 Minutes, No GPU)
See [SETUP_COMMANDS.md](SETUP_COMMANDS.md) for full steps, or run directly with a testnet-only wallet registered on NetUID `794`:
```bash
python -u -m neurons.miner \
  --wallet <YOUR_TESTNET_WALLET> --hotkey <YOUR_HOTKEY> \
  --netuid 794 --network test \
  --host 0.0.0.0 --port 8091 \
  --serve-axon --external-ip <YOUR_PUBLIC_IP> \
  --trusted-validator 5DtTrn5hgmUeATuF5zWWvokvjqxttNVhkxPFRSfP53tVvwcF
```
