# Hourly Volatility-Regime Prediction Subnet (Bittensor v11 — Track 1)

A Bittensor v11 (`bittensor==11.3.17`) subnet on **Testnet NetUID `794`** where miners submit **calibrated probabilities** (`prob_high_vol ∈ [0.0, 1.0]`) predicting whether an asset's **next full UTC hour absolute log return** (`BTCUSDT`, `ETHUSDT`, `SOLUSDT`) will exceed the **median of the previous 168 hourly absolute log returns** (past 7 days).

## Current Record Snapshot
- **Predeclared fixed evaluation window (declared 2027-01-02 UTC):** Evaluate from `2027-01-03 00:00 UTC` inclusive through `2027-01-15 00:00 UTC` exclusive. Freeze the miner and scoring rule for the full window. After it closes, report skill against both the validator baseline and constant `0.5`, with hour-clustered 95% confidence intervals regardless of significance or direction. Do not change the window, miner, or scoring rule after seeing evaluation outcomes.
- **Public round log:** `339` records through `2027-01-01 10:00 UTC`: `132` pre-v4 legacy rounds and `207` aligned-cutoff rounds (`30` before and `177` after the 9-feature deploy). There are `113` records per asset; the only missing hour is `2026-12-29 13:00 UTC`. [Live round dashboard](https://zerox1001.github.io/stoa-prediction-subnet/).
- **Current model (post-deploy, `n=169`):** Skill is `+0.094` vs. the validator baseline (hour-clustered `t=3.08`) and `+0.035` vs. constant `0.5` (`t=1.46`, not significant at 5%). The 177 post-deploy rounds are 59 hourly clusters, not 177 independent time points.
- **Miner swap status:** Fexx's miner is running on Stoa as UID 3. Our miner is not running on Quench yet, so the swap is currently one-way.
- **Older figures below:** The detailed `273`-round result tables are a historical snapshot through `2026-12-31 12:00 UTC`; use the 339-round summary above for current results.

**Public round dashboard:** [GitHub Pages](https://zerox1001.github.io/stoa-prediction-subnet/)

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
  - **UID 1 (`miner`, public axon `142.0.198.228:30808`):** 9-feature causal **OHLCV + weekend** logistic-regression miner (`5DetueuW...`). `neurons/miner.py:extract_ohlcv_features` builds the causal feature vector from closed hourly bars ending at `cutoff_ts`; it went live at `OHLCV_9FEAT_DEPLOY_TS = 1798581987` (2026-12-29 22:06 UTC). The current log contains `177` post-deploy rounds from `2026-12-30 00:00` through `2027-01-01 10:00 UTC`; UID 1 answered `169` and missed 8 rounds. Current skill results are summarized above.
  - **UID 2 (`camper`, local `127.0.0.1:8092`):** constant `0.50` camper miner (`5FBo1GUd...`) — an adversarial control we run ourselves, not a participant.
  - **UID 3 (Fexx's external miner — `5Eh3NLRaMu...`, axon `35.196.8.139:8091`, served at block `8772394`):** Fexx's miner is running on Stoa and is queried over the public internet through `--miner-map`. Our miner intended for Fexx's Quench subnet (Testnet NetUID `692`) is not running there yet; the reciprocal swap is not active on our side. This is a peer-operator arrangement, not a customer relationship: Fexx pays nothing for Stoa and consumes no forecast API.
  - **Local validator-to-miner connection:** Although UID 1 is publicly reachable at `142.0.198.228:30808` for external validators, our own validator runs in the same container and reaches UIDs `1` and `2` locally via `--miner-map` (`127.0.0.1:30808` and `127.0.0.1:8092`); only UID `3` is queried over the public internet.
  - **Historical 273-round snapshot (`2026-12-27 17:00` → `2026-12-31 12:00` UTC — independent candle re-verification at that snapshot: `273/273` verified, `failed=0`; `91` rounds per asset; only missing hour is `2026-12-29 13:00` UTC). The current log has 339 records as summarized above:**
    - **Rounds `1–132` (earlier misaligned version, `horizon_gap_hours` absent / `0`):** Collected before the single-cutoff fix (including the earlier 126-round snapshot), when miners were queried 1h early (`cutoff = hour_start - 3600`) with a `-1h` shifted `hod_rate` while `p_base` used candles up to `hour_start`.
    - **Rounds `133–162` (v4 aligned cutoff before the 9-feature deploy, `horizon_gap_hours = 1`, `cutoff_ts < 1798581987`):** `30` resolved rounds (`5` with `preds=1` — `3` boot rounds at `12-29 14:00` UTC + `2` at `12-29 22:00` UTC during the 9-feature restart — and `25` with `preds=2`; UID 1 answered `25`).
    - **Rounds `163–273` (v4 aligned cutoff after the 9-feature deploy in that snapshot, `cutoff_ts >= 1798581987`, `2026-12-30 00:00` → `2026-12-31 12:00` UTC):** `111` resolved rounds (`37` per asset; UID 1 `107`, UID 2 `111`, UID 3 Fexx `111`).
    - **Latest live results (`report.py`; skill = mean per-round Brier skill vs the stated reference, with standard error and t-statistic):**

      | Slice (rounds) | Miner | n | Skill vs baseline (SE, t) | Skill vs const `0.5` (SE, t) | Brier (base Brier) |
      |---|---|---:|---|---|---|
      | Post-9-feat (`111`) | UID 1 (9-feat) | 107 | `+0.09127` (0.0307, `+2.98`) | `+0.03443` (0.0223, `+1.54`) | 0.24139 (0.26421) |
      | Post-9-feat (`111`) | UID 3 Fexx | 111 | `+0.01327` (0.0320, `+0.42`) | `-0.04085` (0.0193, `-2.12`) | 0.26021 (0.26353) |
      | Post-9-feat (`111`) | UID 2 camper | 111 | `+0.05412` (0.0303, `+1.78`) | `0.00000` (—) | 0.25000 (0.26353) |
      | v4 aligned (`141`) | UID 1 | 132 | `+0.07482` (0.0285, `+2.63`) | `+0.03810` (0.0198, `+1.92`) | 0.24048 (0.25918) |
      | v4 aligned (`141`) | UID 2 camper | 141 | `+0.03089` (0.0266, `+1.16`) | `0.00000` (—) | 0.25000 (0.25772) |
      | Historical snapshot (`273`) | UID 1 | 264 | `+0.05884` (0.0232, `+2.54`) | `+0.00496` (0.0130, `+0.38`) | 0.24876 (0.26347) |
      | Historical snapshot (`273`) | UID 3 Fexx | 111 | `+0.01327` (0.0320, `+0.42`) | `-0.04085` (0.0193, `-2.12`) | 0.26021 (0.26353) |
      | Historical snapshot (`273`) | UID 2 camper | 273 | `+0.05031` (0.0204, `+2.46`) | `0.00000` (—) | 0.25000 (0.26258) |
      | Old misaligned (`132`) | UID 1 | 132 | `+0.04286` (0.0367, `+1.17`) | `-0.02818` (0.0164, `-1.72`) | 0.25705 (0.26776) |

      Post-deploy by asset for UID 1 (vs baseline / vs `0.5`): `BTCUSDT +0.07890 / +0.04039` (`n=35`), `ETHUSDT +0.10620 / +0.00991` (`n=35`), `SOLUSDT +0.08885 / +0.05199` (`n=37`).
      **Read this honestly:** over the live sample the validator baseline has been *worse than constant `0.5`* (baseline Brier `0.2626` over all `273` rounds and `0.2635` post-deploy, vs `0.25`), so the camper "beats baseline" by `+0.05031` (`t=+2.46`, `n=273`) and `+0.05412` post-deploy (`t=+1.78`, `n=111`) — exactly the regime the dual-EMA guard is built for: its `ema_05 == 0.0`, so it still receives `0.0` weight. UID 1's post-deploy edge over the baseline (`+0.09127`, `t=+2.98`, `n=107`) is the first notable live result, but its edge over constant `0.5` is `+0.03443` (`t=+1.54`, `n=107`, not significant at 5%) post-deploy and `+0.00496` (`t=+0.38`, `n=264`) over all committed rounds. The validator console shows successful `set_weights` submissions on `2026-12-31` at `13:00:39` UTC (`extrinsic 8781476-0007`) and `14:00:39` UTC (`extrinsic 8781776-0006`), both `success=True`. At `14:00` UTC, UID 1 was the only miner with both EMAs above `0.004` (`ema_base ≈ 0.0202`, `ema_05 ≈ 0.0090`; UID 3 `ema_05 < 0`, UID 2 camper `ema_05 = 0.0`), so the submitted weights went to UID 1 rather than the UID `0` burn; the exact on-chain weight vector has not been re-read from the metagraph.
- **Kraken/Coinbase Data Difference (US Server):** Because Altare's Dallas server receives `HTTP 451` (US geo-block) from `api.binance.com`, rounds `1–54` (run locally) resolved using `('binance', 'coinbase', 'kraken')` with the miner trained on Binance 1,000h USDT candles, whereas rounds `55–339` (run on Altare US) resolved using **`('coinbase', 'kraken')`** USD candles with the miner falling back to **Kraken (`719` closed 1h USD bars)** / Coinbase (`598` bars). Three transition rounds at `2026-12-28 13:00` (`3dfc39ca`, `e7212ab3`, `a375a4c8`, prior to adding the Kraken/Coinbase fallback) fell back to `0.5000`.
- **Camper Incident & Dual-EMA Fix (2026-12-28):** Under the older single-EMA rule, the constant-`0.50` miner exceeded the weight margin and briefly received weight. The v3 rule now requires both `ema_base` and `ema_05` to exceed `0.004`, so a constant-`0.50` miner with `ema_05 == 0` is excluded. In the earlier 111-round post-deploy snapshot, the camper beat the baseline but remained at zero weight; this is historical evidence, not a current on-chain weight check.
- **Earlier on-chain weight proof (old v1 scoring rule):** On-chain timelocked commit-reveal weight submission **extrinsic `8750882-0007`** (`weights: {0: {1: 1.0}}` after 42 resolved rounds with 0 errors) came from the **earlier v1 rule** (0.5-relative Brier, `WEIGHT_MARGIN = 0.006`, single local miner), *not* the current v3 rule.

## Known Limitations
- **One operator & local validator-to-miner routing:** Validator and UIDs `1`/`2` run under one operator inside a single Altare container; UID `1` publishes a public axon (`142.0.198.228:30808`), **but the validator connects to both miners locally via `127.0.0.1` (`--miner-map`)**. Fexx's UID 3 miner is running on Stoa as the only external participant; our miner is not running on Quench yet. Fexx is a peer operator, **not a customer or forecast-API consumer**. Decentralization remains one third-party miner against two self-run miners.
- **Small live sample, baseline below 0.5, & exchange-source shift:** The current public log has `339` resolved rounds (`132` pre-v4 + `207` aligned, including `177` post-deploy); the current-model sample is `n=169`. UID 1's post-deploy skill is `+0.094` vs baseline (hour-clustered `t=3.08`) but `+0.035` vs constant `0.5` (`t=1.46`, not significant at 5%). Across all rounds its skill vs `0.5` is `+0.01074` (`t=0.66`). The baseline Brier is `0.26337` overall and `0.26469` post-deploy, worse than constant `0.5` (`0.25`); UID 2's constant-`0.50` output therefore beats the baseline but still earns zero weight under the dual-EMA rule. These live results are too small to establish durable skill. The earlier `273`-round snapshot ended at `2026-12-31 12:00 UTC`; from round 55 onward the Altare US validator uses `('coinbase', 'kraken')` USD candles because Binance returns HTTP 451. UID 1 missed 8 of the 177 post-deploy rounds.
- **Warm-up time (~30 hours) & short-run noise:** At 3 rounds/hour (`EMA_ALPHA = 0.002`, `WEIGHT_MARGIN = 0.004`), weights need ~90 rounds (**~30 hours**) to appear for a `+0.024` skill miner; while below margin, 100% weight burns to UID `0`. On untouched Period 3, `margin = 0.004` had `25.6%` zero-weight windows at `N = 500` and `12.5%` at `N = 2000`.
- **Sybil attacks are NOT solved:** Prediction-similarity clustering (`CLUSTER_EPS = 0.015`) caught 10 copies with up to **±0.02 noise** on Period 3 (`0/10` escaped), **but with ±0.05 noise, 8 of 10 copies escaped** (`Model A + 10 copies` climbed to `71.9%` while mean skill only dropped from `+0.0290` to `+0.0267`). In addition, honest miners with very similar models could be falsely grouped (tested on one pair only: `0/24` falsely grouped with `min_MAD = 0.0160`, just above `0.015`).
- **Code-review finding and additional simulated reward leaks (not yet rerun):** [Buğra, Loophole (subnet 770)](https://github.com/mryavascann/loophole) found by reading our code a way for a slow miner to delete lost rounds; in his simulation, this yielded about `90%` of rewards. He only read our code and did not run it. This issue was fixed on `2026-12-30`. He also reported that, in a simulation using the old 5-feature model, a constant `0.42` earned `0.35x` an honest miner's reward and a scaled-down baseline formula earned `0.61x`. These simulation findings have not been rerun with the current 9-feature model. In an offline replay on the 249 aligned post-deploy live rounds, a blind constant `0.58` outscored the recorded 9-feature model (`67.6%` vs `32.4%` weight share).

## Files
- `template/scoring.py` — Shared volatility labeling, `causal_baseline_prob`, baseline-relative Brier skill score, the 5-feature `|log return|` logistic regression used by the **backtest** (`extract_vol_features`; the live default miner uses the 9-feature OHLCV+weekend vector in `neurons/miner.py`), and margin weight calculation
- `template/protocol.py` — Pydantic `PredictionRequest` / `PredictionResponse`
- `neurons/validator.py` — Bittensor v11 `httpx` validator with `bt.http_auth.sign`, hourly pacing, multi-exchange closed-candle oracle, per-hotkey `--miner-map`, and state persistence
- `neurons/miner.py` — Bittensor v11 FastAPI miner using **9-feature causal OHLCV + weekend** logistic regression (`extract_ohlcv_features`), `bt.http_auth.verify`, and `bt.ServeAxon`
- `neurons/camper_miner.py` — Constant `0.50` camper miner for live adversarial comparison
- `simulate_local.py` — Standalone 2,000-round baseline-relative harness (with baseline copier & 10× Sybil copies)
- `tests/test_scoring.py` - Unit tests (`30` tests; the `22`-test scoring/validator subset including the new skipped-miner warning cases passed locally with import stubs, while the FastAPI/miner tests require the full `requirements.txt` runtime) importing real code from `template.scoring`, `neurons.miner`, `neurons.validator`, and `verify.py`, including skipped-miner warnings and round-lifecycle cases (slow miner, late answer, late resolution, oversized response)
- `start.sh`, `verify.py`, `report.py`, `eval_forward.py` (one-command reproducible cohort evaluation, missing-round reconciliation, 6h/12h block-bootstrap CIs, and offline LP alert walkthrough), `rebuild_v3_state.py`, `PITCH.md`, `SETUP_COMMANDS.md`, `SUBMISSION_GUIDE.md`, `watch_slot.py`

## Quick Local Check
```bash
python -m pytest -v
python simulate_local.py
python eval_forward.py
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
