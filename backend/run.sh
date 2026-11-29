#!/usr/bin/env bash
# Runs a backend command with the settings in the API env file.
# Usage: ./run.sh alembic upgrade head | ./run.sh uvicorn app.main:app | ./run.sh pytest
set -euo pipefail
cd "$(dirname "$0")"
set -a
. "${STOCKPILOT_ENV:-/srv/stockpilot-infra/api.env}"
set +a
exec .venv/bin/"$@"
