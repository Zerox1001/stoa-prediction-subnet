"""
camper_miner.py — Baseline 0.50 Camper Miner (Bittensor v11)

Always returns `prob_high_vol = 0.50` on authenticated POST /predict requests.
Used alongside the logistic-regression miner to demonstrate that zero-effort
0.50 camping scores 0.000 and receives 0.0 weight on-chain.
"""

import argparse
import logging
import os
import threading
import time
import uvicorn
import bittensor as bt
from fastapi import FastAPI, HTTPException, Request

from template.protocol import PredictionRequest, PredictionResponse

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("camper_miner")

app = FastAPI(title="0.50 Camper Miner (Bittensor v11)")
nonce_store = bt.http_auth.InMemoryNonceStore(retention=60.0)

STATE = {
    "hotkey_ss58": None,
    "allow_unregistered": True,
    "allowed_hotkeys": set(),
}


@app.get("/health")
async def health():
    return {"status": "ok", "hotkey": STATE["hotkey_ss58"], "mode": "camper_0.50"}


@app.post("/predict", response_model=PredictionResponse)
async def predict(request: Request):
    body = await request.body()
    self_hk = STATE["hotkey_ss58"]
    if not self_hk:
        raise HTTPException(status_code=503, detail="Camper hotkey not initialized")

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

    log.info(
        "caller=%s asset=%s req=%s prob_high_vol=0.5000 (camper)",
        caller.hotkey_ss58[:8],
        req.asset,
        req.request_id[:8],
    )
    return PredictionResponse(request_id=req.request_id, prob_high_vol=0.50)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--wallet", default="owner")
    parser.add_argument("--hotkey", default="camper")
    parser.add_argument("--wallet-path", default=os.path.expanduser("~/.bittensor/wallets"))
    parser.add_argument("--netuid", type=int, default=None)
    parser.add_argument("--network", default="test")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8092)
    parser.add_argument("--trusted-validator", action="append", default=[], help="Trusted validator hotkey SS58 (sr25519)")
    parser.add_argument("--strict-metagraph", action="store_true")
    args = parser.parse_args()

    wallet = bt.Wallet(name=args.wallet, hotkey=args.hotkey, path=args.wallet_path)
    STATE["hotkey_ss58"] = wallet.hotkey.ss58_address
    STATE["allow_unregistered"] = not args.strict_metagraph

    trusted = {hk: bt.CRYPTO_SR25519 for hk in args.trusted_validator}
    if args.netuid is not None:
        sub = bt.Subtensor(network=args.network)
        mg = sub.read("metagraph", netuid=args.netuid)
        STATE["allowed_hotkeys"] = set(mg.get("hotkeys", []))
        for hk in STATE["allowed_hotkeys"]:
            trusted.setdefault(hk, bt.CRYPTO_SR25519)
    if trusted:
        bt.http_auth.configure_verifier(STATE["hotkey_ss58"], trusted_sender_schemes=trusted)
    if args.netuid is not None:
        def _refresh():
            sub_r = bt.Subtensor(network=args.network)
            while True:
                time.sleep(900)
                try:
                    mg_r = sub_r.read("metagraph", netuid=args.netuid)
                    hks_r = set(mg_r.get("hotkeys", []))
                    STATE["allowed_hotkeys"] = hks_r
                    tr = {hk: bt.CRYPTO_SR25519 for hk in args.trusted_validator}
                    for hk in hks_r:
                        tr.setdefault(hk, bt.CRYPTO_SR25519)
                    if tr and STATE["hotkey_ss58"]:
                        bt.http_auth.configure_verifier(STATE["hotkey_ss58"], trusted_sender_schemes=tr)
                except Exception as e:
                    log.warning("metagraph refresh failed: %s", e)
        threading.Thread(target=_refresh, daemon=True).start()

    log.info("Starting camper miner hotkey=%s on %s:%d (trusted=%d)", STATE["hotkey_ss58"], args.host, args.port, len(trusted))
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
