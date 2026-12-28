# One-Page Pitch — Hourly Volatility-Regime Prediction Subnet (NetUID `794`)

## What It Is
A Bittensor v11 (`bittensor==11.3.17`) subnet on **Testnet NetUID `794`** where miners submit calibrated hourly probabilities (`prob_high_vol ∈ [0, 1]`) that the next full UTC hour's absolute log return for `BTCUSDT`, `ETHUSDT`, or `SOLUSDT` will exceed the prior 7-day (168-hour) median. Miners are scored with a **dual-EMA strictly proper Brier skill rule** (`min(ema_base, ema_05) > 0.004`, `EMA_ALPHA = 0.002`), requiring every miner to beat **both** the validator's causal `(last_hour, hour_of_day)` baseline **and** constant `0.50`. When nobody qualifies, 100% weight burns to owner UID `0` and `GET /forecast` returns the causal baseline (`mode="baseline_fallback"`).

## First Customer Hypothesis (Still to Be Validated)
- **Target first customer:** Active **DeFi concentrated-liquidity providers (LPs)** and automated LP vault / dynamic-fee hook builders on volatile BTC/ETH/SOL DEX pools. *(Hypothesis — we have zero paying users today and still need to interview 2–3 real LP operators to confirm willingness to pay.)*
- **What they use today:** Static DEX fee tiers, manual price-range alerts, trailing realized-volatility charts, or automated liquidity vaults that rebalance *after* a volatility spike has already caused adverse selection / impermanent loss.
- **What we would sell:** A simple HTTP/WebSocket API and webhook publishing the subnet's weight-averaged **next-hour high-volatility probability** `P(|r_{t+1}| > med_7d)` for BTC, ETH, and SOL (plus transparent per-miner Brier calibration logs) before each UTC hour starts—giving an LP vault or dynamic-fee hook an advance signal to widen ranges or raise fees ahead of turbulent hours.

## How We Would Reach the First 3 Users
1. **Direct builder outreach (no paid ads):** Contact 10–15 concentrated-LP operators and Uniswap v4 dynamic-fee hook / automated vault developers directly in public DeFi engineering Discords, Telegram groups, and GitHub repositories.
2. **Zero-friction proof before charging:** Offer a free 30-day paper-trading webhook plus an offline replay script so an LP can measure whether acting on our signal reduces rebalancing churn or adverse selection on their own historical pool logs before paying anything.
3. **Convert 3 design partners:** Use feedback from those first 3 testers to decide which horizons (1h vs 4h), assets, and delivery formats (webhook vs on-chain oracle) justify a paid subscription.

## What Keeps the Subnet Funded
- **Today (Bootstrap):** Bittensor subnet emissions (alpha/TAO) incentivize competing miners to beat the validator's free causal baseline without gatekeeping.
- **Long-term sustainability (unproven hypothesis):** Once validated with real LP/risk-desk users, charge monthly API/webhook subscriptions for the aggregated probability feed and direct a share of net revenue toward validator operations and subnet alpha buybacks. We do not claim existing revenue or invented market-size figures.

## Verified Evidence & Honest Limitations
- **Backtest evidence (source: Binance public 1h klines, 4,600 bars × 3 assets ≈ 6.3 months, 8,790 OOS rounds):** Fit 5-feature causal logreg on Period 1 (`1,500h/asset`), selected `WEIGHT_MARGIN = 0.004` on Period 2 (`4,395` rounds), tested on untouched Period 3 (`4,395` rounds). Full OOS mean skill: `skilled = +0.02421`, `base_copier = 0.00000`, `const_05 = -0.00659`, `rand = -0.01991`. On untouched Period 3 (`N = 2000`, `margin = 0.004`, `CLUSTER_EPS = 0.015`), `base_copier = 0.0%`, `const_05 = 0.2%`, and clustering caught 10 copies with up to **±0.02 noise** (`0/10` escaped; `Model A + 10 copies = 29.6%`, `Indep Model B = 61.2%`).
- **Live testnet & product proof (source: Bittensor Testnet NetUID `794`):** Subnet started (block `8746453`), UID 0 validator holds `validator_permit=True`, **two local miners** (UID 1 5-feature logreg + UID 2 `0.50` camper) resolve hourly into `public_rounds.jsonl` (`verify.py`: `6/6` independently verified against public candles), UID `0` burn weights revealed live on-chain (`extrinsic 8754183-0006` → `weights: {0: {0: 1.0}}` at block `8754541`), and the validator exposes a live read-only **`GET /forecast`** consumer API on port `8090`. *(Earlier `extrinsic 8750882-0007` / `{0: {1: 1.0}}` / 42 resolved rounds came from the previous v1 0.5-relative rule.)*
- **Limitations we state upfront:**
  - **One operator & local miners:** Both miners run locally via `--miner-map` (`0` public axons published yet; public VPS guide is in `OUTREACH_AND_VPS_GUIDE.md`).
  - **Small live sample & warm-up:** Live rounds are too few to prove skill on their own; v2 weights require **~30 hours** (~90 rounds at 3 rounds/hour) to clear `0.004` (burning to UID `0` meanwhile) and have short-run variance (`25.6%` zero-weight at 500 rounds, `12.5%` at 2,000 rounds on Period 3).
  - **Sybil attacks are not solved:** On Period 3 with **±0.05 noise**, **8 of 10 copies escaped** clustering (`Model A + 10 copies = 71.9%`, `Indep Model B = 22.5%`). Honest miners with very similar models could also be grouped (tested on one pair only: `0/24` grouped, `min_MAD = 0.0160`).
  - **Unvalidated customer willingness to pay:** Zero paying LPs yet; outreach to 2–3 real DeFi LP operators is the immediate next step.
