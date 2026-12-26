"""
watch_slot.py — Read-only Bittensor testnet subnet-creation slot watcher (bittensor==11.3.17).

Recalculates remaining blocks every 30 seconds from:
  - current block (`sub.block`)
  - `SubtensorModule.NetworkRateLimit`
  - latest block in `SubtensorModule.NetworkRegisteredAt`

Never touches any wallet or submits any transaction.
"""

import argparse
import time
import bittensor as bt


def check_slot(sub: bt.Subtensor) -> tuple[int, int, int, int, int]:
    blk = sub.block
    rl = sub.query(bt.storage.SubtensorModule.NetworkRateLimit)
    reg_list = sub.query_map(bt.storage.SubtensorModule.NetworkRegisteredAt)
    last_netuid, last_blk = max(reg_list, key=lambda kv: kv[1])
    unlock_blk = last_blk + rl
    remaining = max(0, unlock_blk - blk)
    return blk, last_netuid, last_blk, unlock_blk, remaining


def main():
    parser = argparse.ArgumentParser(description="Watch Bittensor testnet subnet creation slot (read-only)")
    parser.add_argument("--interval", type=int, default=30, help="Poll interval in seconds (default: 30)")
    parser.add_argument("--once", action="store_true", help="Run a single check and exit")
    args = parser.parse_args()

    sub = bt.Subtensor(network="test")
    while True:
        try:
            blk, last_netuid, last_blk, unlock_blk, remaining = check_slot(sub)
            mins = remaining * 12 / 60.0
            print(
                f"block={blk} | last_subnet={last_netuid}@{last_blk} | "
                f"unlock={unlock_blk} | blocks_left={remaining} (~{mins:.1f}m)",
                flush=True,
            )
            if remaining == 0:
                print("\aGO", flush=True)
                if args.once:
                    break
        except Exception as e:
            print(f"[warn] query failed: {e}", flush=True)

        if args.once:
            break
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
