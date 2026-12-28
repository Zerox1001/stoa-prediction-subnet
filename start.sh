#!/usr/bin/env bash
# Start (or restart) the Stoa testnet NetUID 794 neurons in tmux session "stoa794"
# using v3 dual-EMA state (validator_state_v3.json).
set -euo pipefail

SESSION="stoa794"
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_ACTIVATE="${VENV_ACTIVATE:-$HOME/bt-venv/bin/activate}"

VAL_HK="5DtTrn5hgmUeATuF5zWWvokvjqxttNVhkxPFRSfP53tVvwcF"
MINER_HK="5DetueuWWqWcxdyXNzmnQnSM9Qb1ss6NwU7guKh2EUdxKJZg"
CAMPER_HK="5FBo1GUdRsHowYDaHetWNFAXf6YKWouomndPC5mPEQoZqbWt"
STATE_FILE="validator_state_v3.json"

mkdir -p "$REPO_DIR/logs"

if tmux has-session -t "$SESSION" 2>/dev/null; then
    echo "tmux session '$SESSION' already exists. Attach with: tmux attach -t $SESSION"
    echo "To restart only the validator, kill window '$SESSION:validator' first."
    exit 1
fi

tmux new-session -d -s "$SESSION" -n miner \
    "source $VENV_ACTIVATE && cd $REPO_DIR && python -u -m neurons.miner --wallet owner --hotkey miner --netuid 794 --network test --host 127.0.0.1 --port 8091 --trusted-validator $VAL_HK 2>&1 | tee -a logs/miner.log"

tmux new-window -t "$SESSION" -n camper \
    "source $VENV_ACTIVATE && cd $REPO_DIR && python -u -m neurons.camper_miner --wallet owner --hotkey camper --netuid 794 --network test --host 127.0.0.1 --port 8092 --trusted-validator $VAL_HK 2>&1 | tee -a logs/camper.log"

tmux new-window -t "$SESSION" -n validator \
    "source $VENV_ACTIVATE && cd $REPO_DIR && python -u -m neurons.validator --wallet owner --hotkey validator --netuid 794 --network test --miner-map ${MINER_HK}=http://127.0.0.1:8091 --miner-map ${CAMPER_HK}=http://127.0.0.1:8092 --state-file $STATE_FILE --api-port 8090 2>&1 | tee -a logs/validator.log"

echo "Started tmux session '$SESSION' (miner:8091, camper:8092, validator:8090, state=$STATE_FILE)."
echo "Attach with: tmux attach -t $SESSION"
