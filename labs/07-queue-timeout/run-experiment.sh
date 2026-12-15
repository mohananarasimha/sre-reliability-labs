#!/usr/bin/env bash
# Lab 07 reuses the Lab 05 stack with naive retries. The only change is
# QUEUE_TIMEOUT_MS. 0 is the same-day control: every admitted request is served.
set -euo pipefail

RUN_ID="${1:-1}"
TIMEOUT_MS="${2:-150}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LAB05="${SCRIPT_DIR}/../05-retry-storm-metastability"

if [[ "${TIMEOUT_MS}" == "0" ]]; then
  NAME="control"
else
  NAME="queue-timeout-${TIMEOUT_MS}ms"
fi

export QUEUE_TIMEOUT_MS="${TIMEOUT_MS}"
export ADMIT_MAX_WAIT_MS=0
export RUN_LABEL="lab07-${NAME}"
docker compose -f "${LAB05}/docker-compose.yml" build backend
bash "${LAB05}/run-experiment.sh" naive "${RUN_ID}"

mkdir -p "${SCRIPT_DIR}/results"
cp "${LAB05}/tmp/${RUN_LABEL}-run${RUN_ID}-summary.json" \
  "${SCRIPT_DIR}/results/${NAME}-run${RUN_ID}-summary.json"
echo "[lab07] Wrote results/${NAME}-run${RUN_ID}-summary.json"
