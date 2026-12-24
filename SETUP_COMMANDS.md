# Bittensor Testnet Deployment Commands

1. **Install dependencies**
```bash
pip install -r requirements.txt
```

2. **Create wallet (coldkey + hotkey) & fund via testnet faucet**
```bash
btcli wallet new_coldkey --wallet.name owner
btcli wallet new_hotkey --wallet.name owner --wallet.hotkey validator
btcli wallet new_hotkey --wallet.name owner --wallet.hotkey miner
```

3. **Register subnet on Bittensor Testnet**
```bash
btcli subnet create --subtensor.network test --wallet.name owner
```
Save the returned **Testnet NetUID** (e.g., `<NETUID>`).

4. **Register miner & validator hotkeys**
```bash
btcli subnet register --netuid <NETUID> --subtensor.network test --wallet.name owner --wallet.hotkey validator
btcli subnet register --netuid <NETUID> --subtensor.network test --wallet.name owner --wallet.hotkey miner
```

5. **Run validator & miner (against cloned `bittensor-subnet-template`)**
```bash
python neurons/validator.py --netuid <NETUID> --subtensor.network test --wallet.name owner --wallet.hotkey validator --logging.debug
python neurons/miner.py --netuid <NETUID> --subtensor.network test --wallet.name owner --wallet.hotkey miner --logging.debug
```
