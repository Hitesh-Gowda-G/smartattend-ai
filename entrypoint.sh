#!/usr/bin/env sh
set -e

PORT_NUM="${PORT:-5000}"

if [ "${AUTO_INIT_DB:-false}" = "true" ]; then
    echo "Initializing MySQL schema..."
    if [ "${SEED_DEMO_DATA:-false}" = "true" ]; then
        python -m database.init_db --seed
    else
        python -m database.init_db
    fi
fi

echo "Starting SmartAttend AI with Gunicorn on 0.0.0.0:${PORT_NUM}..."
exec gunicorn \
    --bind "0.0.0.0:${PORT_NUM}" \
    --workers 1 \
    --threads 4 \
    --timeout 180 \
    --access-logfile - \
    --error-logfile - \
    "app:app"
