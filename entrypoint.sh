#!/usr/bin/env sh
set -e

PORT_NUM="${PORT:-5000}"

if [ "${AUTO_INIT_DB:-false}" = "true" ]; then
    echo "Initializing MySQL schema (with retries)..."
    ATTEMPT=1
    MAX_ATTEMPTS=5
    while [ "$ATTEMPT" -le "$MAX_ATTEMPTS" ]; do
        if [ "${SEED_DEMO_DATA:-false}" = "true" ]; then
            if python -m database.init_db --seed; then
                break
            fi
        else
            if python -m database.init_db; then
                break
            fi
        fi
        echo "Database init attempt ${ATTEMPT}/${MAX_ATTEMPTS} failed; retrying in 3s..."
        ATTEMPT=$((ATTEMPT + 1))
        sleep 3
    done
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
