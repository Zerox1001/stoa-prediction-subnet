"""
miner.py — Calibrated Prediction Scoring Subnet (Bittensor v11)

FastAPI HTTP miner returning calibrated `prob_up` in [0.0, 1.0].
Incoming POST /predict requests are authenticated with `bt.http_auth.verify`.
"""

import argparse
import logging
import os
import requests
import uvicorn
import bittensor as bt
from fastapi import FastAPI, HTTPException, Request

from template.protocol import PredictionRequest, PredictionResponse
from template.scoring import momentum_to_prob

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("miner")

app = FastAPI(title="Calibrated Prediction Miner (Bittensor v11)")
nonce_store = bt.http_auth.InMemoryNonceStore(retention=60.0)

STATE = {
    "hotkey_ss58": None,
    "allow_unregistered": True,
    "allowed_hotkeys": set(),
}


def fetch_recent_return(asset: str = "BTCUSDT", lookback_minutes: int = 15) -> float:
    """Simple recent percentage return from Binance 1m klines."""
    r = requests.get(
        "https://api.binance.com/api/v3/klines",
        params={"symbol": asset, "interval": "1m", "limit": lookback_minutes},
        timeout=5,
    )
    r.raise_for_status()
    klines = r.json()
    if len(klines) < 2:
        return 0.0
    open_price = float(klines[0][1])
    close_price = float(klines[-1][4])
    if open_price <= 0:
        return 0.0
    return (close_price - open_price) / open_price


@app.get("/health")
async def health():
    return {"status": "ok", "hotkey": STATE["hotkey_ss58"]}


@app.post("/predict", response_model=PredictionResponse)
async def predict(request: Request):
    body = await request.body()
    self_hk = STATE["hotkey_ss58"]
    if not self_hk:
        raise HTTPException(status_code=503, detail="Miner hotkey not initialized")

    try:
        caller = bt.http_auth.verify(
            request.headers,
            body,
            method="POST",
            path="/predict",
            self_hotkey_ss58=self_hk,
            nonce_store=nonce_store,
        )
    except bt.http_auth.AuthError as e:
        raise HTTPException(status_code=401, detail=f"Auth failed: {e}")

    if not STATE["allow_unregistered"] and caller.hotkey_ss58 not in STATE["allowed_hotkeys"]:
        raise HTTPException(status_code=403, detail="Caller hotkey not in metagraph")

    try:
        req = PredictionRequest.model_validate_json(body)
    except Exception as e:
        raise HTTPException(status_code=422, detail=f"Invalid request payload: {e}")

    try:
        ret = fetch_recent_return(req.asset, lookback_minutes=15)
        prob_up = momentum_to_prob(ret)
    except Exception as e:
        log.warning("fallback to 0.50 due to error: %s", e)
        prob_up = 0.50

    prob_up = round(prob_up, 4)
    log.info(
        "caller=%s asset=%s req=%s prob_up=%.4f",
        caller.hotkey_ss58[:8],
        req.asset,
        req.request_id[:8],
        prob_up,
    )
    return PredictionResponse(request_id=req.request_id, prob_up=prob_up)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--wallet", default="owner")
    parser.add_argument("--hotkey", default="miner")
    parser.add_argument("--wallet-path", default=os.path.expanduser("~/.bittensor/wallets"))
    parser.add_argument("--netuid", type=int, default=None)
    parser.add_argument("--network", default="test")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8091)
    parser.add_argument("--external-ip", default=None, help="Public IP to publish via ServeAxon")
    parser.add_argument("--serve-axon", action="store_true", help="Publish ip:port on-chain with bt.ServeAxon")
    parser.add_argument("--trusted-validator", action="append", default=[], help="Trusted validator hotkey SS58 (sr25519)")
    parser.add_argument("--strict-metagraph", action="store_true")
    args = parser.parse_args()

    wallet = bt.Wallet(name=args.wallet, hotkey=args.hotkey, path=args.wallet_path)
    STATE["hotkey_ss58"] = wallet.hotkey.ss58_address
    STATE["allow_unregistered"] = not args.strict_metagraph

    trusted = {hk: bt.CRYPTO_SR25519 for hk in args.trusted_validator}
    if args.netuid is not None:
        sub = bt.Subtensor(network=args.network)
        mg = sub.metagraph(args.netuid)
        STATE["allowed_hotkeys"] = {n.hotkey for n in mg.neurons}
        for hk in STATE["allowed_hotkeys"]:
            trusted.setdefault(hk, bt.CRYPTO_SR25519)
        if args.serve_axon and args.external_ip:
            res = sub.submit(
                bt.ServeAxon(netuid=args.netuid, ip=args.external_ip, port=args.port, protocol=4, version=1),
                wallet=wallet,
            )
            log.info("ServeAxon published %s:%d -> %s", args.external_ip, args.port, res)
    if trusted:
        bt.http_auth.configure_verifier(STATE["hotkey_ss58"], trusted_sender_schemes=trusted)

    log.info("Starting miner hotkey=%s on %s:%d (trusted=%d)", STATE["hotkey_ss58"], args.host, args.port, len(trusted))
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
