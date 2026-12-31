# Outreach & Public Axon Deployment Guide (NetUID 794)

## 1. Public Axon Deployment (`ActiveAxons > 0` on NetUID 794)
To let outside miners and validators connect without `--miner-map`, run on a small Ubuntu VPS (e.g. $5/mo Hetzner/DigitalOcean/Vultr with public IP `<PUBLIC_IP>` and TCP ports `8090`, `8091` open):

```bash
git clone https://github.com/Zerox1001/stoa-prediction-subnet.git
cd stoa-prediction-subnet
python3 -m venv ~/bt-venv && source ~/bt-venv/bin/activate
pip install -r requirements.txt

# Copy ONLY your testnet-only hotkeys (never mainnet keys) to ~/.bittensor/wallets/owner/hotkeys/

# Start miner & publish ip:port on-chain with bt.ServeAxon (auto-refreshes trusted validators every 15m):
python -u -m neurons.miner \
  --wallet owner --hotkey miner \
  --netuid 794 --network test \
  --host 0.0.0.0 --port 8091 \
  --serve-axon --external-ip <PUBLIC_IP>

# Start validator (discovers miners via on-chain axon + exposes consumer GET /forecast on :8090):
python -u -m neurons.validator \
  --wallet owner --hotkey validator \
  --netuid 794 --network test \
  --state-file validator_state_v4.json \
  --api-port 8090
```

Verify consumer API live:
```bash
curl -s http://<PUBLIC_IP>:8090/forecast | python3 -m json.tool
```

---

## 2. Short Non-Spammy Outreach Message for 2–3 Real DeFi LPs / Uniswap v4 Hook Builders
Send directly in public Uniswap v4 / Aerodrome / DeFi LP Discord or Telegram channels (or to active LP vault repos on GitHub):

> Hey [Name] — I'm building an open Bittensor testnet subnet (NetUID 794) that outputs a calibrated 1-hour volatility-regime probability (`P(|next-hour return| > 7d median)`) for BTC/ETH/SOL before each UTC hour starts, scored against a public multi-exchange baseline.
>
> Quick sanity check from someone actually managing concentrated LP positions / dynamic-fee hooks:
> 1. Would a 1-hour-ahead high-volatility probability webhook (`GET /forecast`) actually be useful for widening ranges or bumping fees before volatile hours, or do you need magnitude/quantiles on specific DEX pairs (e.g. ETH/USDC) instead?
> 2. If it's useful, I'd love to send you a free 30-day paper-trading webhook + offline replay script — no strings attached, just honest feedback.

*(Record their real answers — even a "no, I'd only pay if you added 4h magnitude on ETH/USDC" quote makes your Go-to-Market pitch dramatically stronger for judges!)*
