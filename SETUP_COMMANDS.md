# Bittensor v11 (`bittensor==11.3.17`) Deployment Commands — NetUID `794`

## Join Testnet NetUID `794` as an External Miner (No GPU Required)

1. **Clone & install dependencies (Python 3.10–3.14):**
```bash
git clone https://github.com/Zerox1001/stoa-prediction-subnet.git
cd stoa-prediction-subnet
python3 -m venv ~/bt-venv && source ~/bt-venv/bin/activate
pip install -r requirements.txt
```

2. **Create a testnet-only wallet & fund via faucet (`https://taoswap.org/testnet-faucet`):**
```bash
btcli wallet new-coldkey --wallet testnet_miner
btcli wallet new-hotkey --wallet testnet_miner --hotkey miner
```

3. **Register your hotkey on Testnet NetUID `794`:**
```bash
btcli subnet register --netuid 794 --network test --wallet testnet_miner --hotkey miner
```

4. **Start the miner & publish your public `IP:port` on-chain (`bt.ServeAxon`):**
Open TCP port `8091` (or any port you choose) on your VPS/firewall, then run:
```bash
python -u -m neurons.miner \
  --wallet testnet_miner --hotkey miner \
  --netuid 794 --network test \
  --host 0.0.0.0 --port 8091 \
  --serve-axon --external-ip <YOUR_PUBLIC_IP> \
  --trusted-validator 5DtTrn5hgmUeATuF5zWWvokvjqxttNVhkxPFRSfP53tVvwcF
```
Verify your miner is reachable:
```bash
curl -s http://<YOUR_PUBLIC_IP>:8091/health
```
The NetUID `794` validator auto-discovers newly registered on-chain axons every round — no manual allowlisting required.

---

## Run a Validator on Testnet NetUID `794`
```bash
python -u -m neurons.validator \
  --wallet owner --hotkey validator \
  --netuid 794 --network test \
  --state-file validator_state_v4.json \
  --api-port 8090
```
*(Optional: add repeatable `--miner-map <HOTKEY>=http://127.0.0.1:<PORT>` flags for local development miners.)*
