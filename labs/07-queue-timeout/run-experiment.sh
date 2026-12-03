#!/usr/bin/env bash
# Lab 07 reuses the Lab 05 stack. The only change from Lab 05's naive policy
# is QUEUE_TIMEOUT_MS=200, equal to the frontend's per-attempt timeout.
set -euo pipefail

RUN_ID="${1:-1}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LAB05="${SCRIPT_DIR}/../05-retry-storm-metastability"

export QUEUE_TIMEOUT_MS=200
docker compose -f "${LAB05}/docker-compose.yml" build backend
bash "${LAB05}/run-experiment.sh" naive "${RUN_ID}"

mkdir -p "${SCRIPT_DIR}/results"
cp "${LAB05}/tmp/naive-run${RUN_ID}-summary.json" \
  "${SCRIPT_DIR}/results/queue-timeout-run${RUN_ID}-summary.json"
echo "[lab07] Wrote results/queue-timeout-run${RUN_ID}-summary.json"
