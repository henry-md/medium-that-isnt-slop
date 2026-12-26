#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
umask 077
export DATABASE_URL=postgresql:///mtis SHARED_SECRET_FILE="$HOME/.config/medium-that-isnt-slop/shared-secret"
export GROKBOT_WEBHOOK_URL="" PUBLIC_BASE_URL="${PUBLIC_BASE_URL:-http://192.168.1.171:8787}"
export HF_HUB_DISABLE_XET=1
unset SHARED_SECRET EMBED_FAKE
mkdir -p .logs
exec uv run uvicorn app.main:app --host 0.0.0.0 --port 8787 --no-access-log
