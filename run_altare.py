"""Supervisor entrypoint for running Stoa (NetUID 794) inside an Altare Python container.

Starts:
  1. neurons.miner        on 0.0.0.0:<SERVER_PORT> with --serve-axon (--external-ip <EXTERNAL_IP>)
  2. neurons.camper_miner on 127.0.0.1:8092
  3. neurons.validator    with --state-file validator_state_v4.json --api-port 8090

Required uploaded files under <WALLET_PATH>/owner/ (testnet-only hotkeys, NEVER upload coldkey private file):
  - coldkeypub.txt
  - hotkeys/validator
  - hotkeys/miner
  - hotkeys/camper
"""

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
WALLET_NAME = os.environ.get("WALLET_NAME", "owner")
WALLET_PATH = Path(os.environ.get("WALLET_PATH", str(BASE_DIR / ".bittensor" / "wallets")))
NETUID = os.environ.get("NETUID", "794")
NETWORK = os.environ.get("NETWORK", "test")
EXTERNAL_IP = os.environ.get("EXTERNAL_IP", "142.0.198.228")
PUBLIC_PORT = os.environ.get("SERVER_PORT", "30808")
CAMPER_PORT = os.environ.get("CAMPER_PORT", "8092")
API_PORT = os.environ.get("API_PORT", "8090")
STATE_FILE = os.environ.get("STATE_FILE", "validator_state_v4.json")

VAL_HK = "5DtTrn5hgmUeATuF5zWWvokvjqxttNVhkxPFRSfP53tVvwcF"
MINER_HK = "5DetueuWWqWcxdyXNzmnQnSM9Qb1ss6NwU7guKh2EUdxKJZg"
CAMPER_HK = "5FBo1GUdRsHowYDaHetWNFAXf6YKWouomndPC5mPEQoZqbWt"


def _build_env() -> dict[str, str]:
    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    # Ensure Altare's --prefix .local site-packages are visible to child processes.
    py_ver = f"python{sys.version_info.major}.{sys.version_info.minor}"
    local_site = BASE_DIR / ".local" / "lib" / py_ver / "site-packages"
    existing = env.get("PYTHONPATH", "")
    paths = [str(BASE_DIR)]
    if local_site.exists():
        paths.append(str(local_site))
    if existing:
        paths.append(existing)
    env["PYTHONPATH"] = os.pathsep.join(paths)
    return env


def _check_hotkeys() -> bool:
    wallet_dir = WALLET_PATH / WALLET_NAME
    required = [
        wallet_dir / "coldkeypub.txt",
        wallet_dir / "hotkeys" / "validator",
        wallet_dir / "hotkeys" / "miner",
        wallet_dir / "hotkeys" / "camper",
    ]
    missing = [str(p) for p in required if not p.exists()]
    if missing:
        print("[run_altare] Missing required testnet wallet files:", flush=True)
        for m in missing:
            print(f"  - {m}", flush=True)
        print(
            "[run_altare] Upload ONLY coldkeypub.txt and hotkeys/{validator,miner,camper} "
            "(never the private coldkey) via Altare Files/SFTP, then restart.",
            flush=True,
        )
        return False
    return True


def _process_specs() -> list[tuple[str, list[str]]]:
    py = sys.executable
    wp = str(WALLET_PATH)
    return [
        (
            "miner",
            [
                py, "-u", "-m", "neurons.miner",
                "--wallet", WALLET_NAME,
                "--hotkey", "miner",
                "--wallet-path", wp,
                "--netuid", NETUID,
                "--network", NETWORK,
                "--host", "0.0.0.0",
                "--port", PUBLIC_PORT,
                "--serve-axon",
                "--external-ip", EXTERNAL_IP,
                "--trusted-validator", VAL_HK,
            ],
        ),
        (
            "camper",
            [
                py, "-u", "-m", "neurons.camper_miner",
                "--wallet", WALLET_NAME,
                "--hotkey", "camper",
                "--wallet-path", wp,
                "--netuid", NETUID,
                "--network", NETWORK,
                "--host", "127.0.0.1",
                "--port", CAMPER_PORT,
                "--trusted-validator", VAL_HK,
            ],
        ),
        (
            "validator",
            [
                py, "-u", "-m", "neurons.validator",
                "--wallet", WALLET_NAME,
                "--hotkey", "validator",
                "--wallet-path", wp,
                "--netuid", NETUID,
                "--network", NETWORK,
                "--miner-map", f"{MINER_HK}=http://127.0.0.1:{PUBLIC_PORT}",
                "--miner-map", f"{CAMPER_HK}=http://127.0.0.1:{CAMPER_PORT}",
                "--state-file", STATE_FILE,
                "--api-port", API_PORT,
            ],
        ),
    ]


def _ensure_dependencies(env: dict[str, str]) -> None:
    """Install requirements.txt into .local using /home/container/.tmp (avoids tiny /tmp tmpfs)."""
    check = subprocess.run(
        [sys.executable, "-c", "import bittensor, fastapi, uvicorn, httpx, numpy, requests"],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    if check.returncode == 0:
        return

    tmp_dir = BASE_DIR / ".tmp"
    tmp_dir.mkdir(exist_ok=True)
    pip_env = env.copy()
    pip_env["TMPDIR"] = str(tmp_dir)
    pip_env["TEMP"] = str(tmp_dir)
    pip_env["TMP"] = str(tmp_dir)
    pip_env["PIP_CACHE_DIR"] = str(tmp_dir / "pip-cache")
    print("[run_altare] Installing requirements.txt into .local (TMPDIR=/home/container/.tmp)...", flush=True)
    res = subprocess.run(
        [
            sys.executable, "-m", "pip", "install",
            "--no-cache-dir",
            "--prefix", str(BASE_DIR / ".local"),
            "-r", str(BASE_DIR / "requirements.txt"),
        ],
        env=pip_env,
    )
    if res.returncode != 0:
        raise RuntimeError(f"pip install failed with exit code {res.returncode}")


def main() -> int:
    os.chdir(BASE_DIR)
    (BASE_DIR / "logs").mkdir(exist_ok=True)
    if not _check_hotkeys():
        return 1

    env = _build_env()
    _ensure_dependencies(env)
    # Refresh PYTHONPATH in case .local/lib/pythonX.Y/site-packages was just created.
    env = _build_env()
    specs = _process_specs()
    procs: dict[str, subprocess.Popen] = {}
    stopping = False

    def _handle_stop(signum, _frame):
        nonlocal stopping
        stopping = True
        print(f"[run_altare] Received signal {signum}; stopping all neurons...", flush=True)
        for name, p in procs.items():
            if p.poll() is None:
                p.terminate()

    signal.signal(signal.SIGTERM, _handle_stop)
    signal.signal(signal.SIGINT, _handle_stop)

    # Start miners first so they are listening before validator starts.
    for name, cmd in specs:
        print(f"[run_altare] Starting {name}: {' '.join(cmd)}", flush=True)
        procs[name] = subprocess.Popen(cmd, env=env)
        if name in ("miner", "camper"):
            time.sleep(3)

    while not stopping:
        for name, cmd in specs:
            p = procs[name]
            rc = p.poll()
            if rc is not None and not stopping:
                print(f"[run_altare] {name} exited with code {rc}; restarting in 5s...", flush=True)
                time.sleep(5)
                if not stopping:
                    procs[name] = subprocess.Popen(cmd, env=env)
        time.sleep(2)

    for p in procs.values():
        try:
            p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            p.kill()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
