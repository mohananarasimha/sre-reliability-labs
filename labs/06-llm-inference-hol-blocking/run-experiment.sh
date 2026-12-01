#!/usr/bin/env bash
# One Lab 06 trial: fresh engine with POLICY, seeded open-loop client, 1 s engine stats.
#   run-experiment.sh <fifo|cancel|admission> [run_id]
# Trial N uses seed 5+N for every policy, so policies within a trial see identical arrivals.
set -euo pipefail

POLICY="${1:-}"
RUN_ID="${2:-1}"

case "${POLICY}" in
  fifo|cancel|admission) ;;
  *) echo "Usage: $0 <fifo|cancel|admission> [run_id]" >&2; exit 1 ;;
esac
[[ "${RUN_ID}" =~ ^[0-9]+$ ]] || { echo "run_id must be a number" >&2; exit 1; }

SEED=$((5 + RUN_ID))
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TMP_DIR="${SCRIPT_DIR}/tmp"
RESULTS_DIR="${SCRIPT_DIR}/results"
mkdir -p "${TMP_DIR}" "${RESULTS_DIR}"
PREFIX="${TMP_DIR}/${POLICY}-run${RUN_ID}"
CLIENT_LOG="${PREFIX}-client.jsonl"
STATS_LOG="${PREFIX}-stats.jsonl"

compose() {
  POLICY="${POLICY}" SEED="${SEED}" docker compose -f "${SCRIPT_DIR}/docker-compose.yml" "$@"
}

echo "[lab06] Fresh stack: policy=${POLICY}, run=${RUN_ID}, seed=${SEED}"
compose --profile client down --remove-orphans >/dev/null 2>&1 || true
compose up -d --wait engine >/dev/null
actual="$(curl -fsS http://127.0.0.1:8087/health | python3 -c 'import json,sys; print(json.load(sys.stdin)["policy"])')"
if [[ "${actual}" != "${POLICY}" ]]; then
  echo "[lab06] ERROR: engine reports policy=${actual}, expected ${POLICY}" >&2
  exit 1
fi

: > "${CLIENT_LOG}"
: > "${STATS_LOG}"
compose --profile client run --rm -T loadclient > "${CLIENT_LOG}" 2>"${PREFIX}-client.stderr" &
CLIENT_PID=$!

(
  while kill -0 "${CLIENT_PID}" >/dev/null 2>&1; do
    epoch="$(python3 -c 'import time; print(f"{time.time():.3f}")')"
    eng="$(curl -fsS -m 1 http://127.0.0.1:8087/stats 2>/dev/null || echo null)"
    echo "{\"epoch\": ${epoch}, \"engine\": ${eng}}" >> "${STATS_LOG}"
    sleep 1
  done
) &
POLLER_PID=$!

cleanup() {
  kill "${POLLER_PID}" >/dev/null 2>&1 || true
  kill "${CLIENT_PID}" >/dev/null 2>&1 || true
}
trap cleanup EXIT

wait "${CLIENT_PID}"
sleep 1.5
cleanup
trap - EXIT

python3 "${SCRIPT_DIR}/summarize.py" --policy "${POLICY}" --run "${RUN_ID}" \
  --client "${CLIENT_LOG}" --stats "${STATS_LOG}" \
  --out "${RESULTS_DIR}/${POLICY}-run${RUN_ID}-summary.json"

compose down >/dev/null
echo "[lab06] Raw logs: ${PREFIX}-*"
