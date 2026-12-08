#!/usr/bin/env bash
# Lab 08 reuses the Lab 05 stack. Naive retries, no queue timeout.
# The only change is ADMIT_MAX_WAIT_MS=200: refuse a request whose queue
# wait, at the current service time, would already miss the attempt timeout.
set -euo pipefail

RUN_ID="${1:-1}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LAB05="${SCRIPT_DIR}/../05-retry-storm-metastability"

export QUEUE_TIMEOUT_MS=0
export ADMIT_MAX_WAIT_MS=200
docker compose -f "${LAB05}/docker-compose.yml" build backend
bash "${LAB05}/run-experiment.sh" naive "${RUN_ID}"

mkdir -p "${SCRIPT_DIR}/results"
cp "${LAB05}/tmp/naive-run${RUN_ID}-summary.json" \
  "${SCRIPT_DIR}/results/admission-run${RUN_ID}-summary.json"
echo "[lab08] Wrote results/admission-run${RUN_ID}-summary.json"
