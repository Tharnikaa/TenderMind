#!/usr/bin/env bash

cd /opt/render/project/src/tendermind

echo "Starting TenderMind background worker..."

python -u worker.py &
WORKER_PID=$!

echo "Starting TenderMind Streamlit application..."

streamlit run app.py \
    --server.address 0.0.0.0 \
    --server.port "${PORT:-8501}" &
APP_PID=$!

cleanup() {
    echo "Stopping TenderMind processes..."
    kill "$WORKER_PID" "$APP_PID" 2>/dev/null || true
    wait "$WORKER_PID" "$APP_PID" 2>/dev/null || true
}

trap cleanup EXIT TERM INT

wait -n "$WORKER_PID" "$APP_PID"
