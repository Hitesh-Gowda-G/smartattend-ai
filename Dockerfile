FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    INSIGHTFACE_ROOT=/app/models/insightface \
    APP_HOST=0.0.0.0 \
    PORT=5000

WORKDIR /app

# OpenCV and ONNX Runtime system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgl1 \
    libglib2.0-0 \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt gunicorn

COPY . .

# Pre-download InsightFace models into /app/models/insightface at image build time
RUN python -c "from ml.face_engine import face_engine; print(face_engine.warmup())" \
    && mkdir -p /app/static/uploads/profiles /app/instance \
    && chmod +x /app/entrypoint.sh

EXPOSE 5000

HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.getenv(\"PORT\", 5000)}/api/health')" || exit 1

ENTRYPOINT ["/app/entrypoint.sh"]
