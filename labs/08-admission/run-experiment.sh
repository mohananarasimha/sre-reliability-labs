#!/usr/bin/env bash
# Lab 08 reuses the Lab 05 stack with naive retries and no queue timeout.
# The only change is ADMIT_MAX_WAIT_MS: refuse a request whose estimated queue
# wait, at the current service time, is at least that many milliseconds.
# The same-day control is Lab 07's `make control`.
set -euo pipefail

RUN_ID="${1:-1}"
ADMIT_MS="${2:-150}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LAB05="${SCRIPT_DIR}/../05-retry-storm-metastability"
NAME="admission-${ADMIT_MS}ms"

export QUEUE_TIMEOUT_MS=0
export ADMIT_MAX_WAIT_MS="${ADMIT_MS}"
export RUN_LABEL="lab08-${NAME}"
docker compose -f "${LAB05}/docker-compose.yml" build backend
bash "${LAB05}/run-experiment.sh" naive "${RUN_ID}"

mkdir -p "${SCRIPT_DIR}/results"
cp "${LAB05}/tmp/${RUN_LABEL}-run${RUN_ID}-summary.json" \
  "${SCRIPT_DIR}/results/${NAME}-run${RUN_ID}-summary.json"
echo "[lab08] Wrote results/${NAME}-run${RUN_ID}-summary.json"
