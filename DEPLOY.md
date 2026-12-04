# Cloud Deployment Guide — SmartAttend AI

SmartAttend AI runs **Python (Flask + Gunicorn)**, **InsightFace + ONNX Runtime + OpenCV**, and **MySQL 8.0**. Because it uses persistent ML models in memory and a MySQL database, deploy it on a Docker/container host rather than a static-only host.

---

## Before You Deploy: Generate Production Secrets

Run this once locally to generate a secure `SECRET_KEY` and `BIOMETRIC_ENCRYPTION_KEY`:

```powershell
.\.venv\Scripts\python.exe -c "import secrets; from cryptography.fernet import Fernet; print('SECRET_KEY=' + secrets.token_urlsafe(48)); print('BIOMETRIC_ENCRYPTION_KEY=' + Fernet.generate_key().decode())"
```

> **Important:** Always set `BIOMETRIC_ENCRYPTION_KEY` explicitly as a cloud environment variable so encrypted face embeddings remain readable across container restarts and redeployments.

---

## Option A: Deploy on Railway (Simplest — Includes Built-in MySQL)

1. Push this project folder to a **GitHub** repository (`.env`, `.venv/`, `instance/`, and `models/` are already excluded in `.gitignore`).
2. Create a project on **Railway** and add:
   - **MySQL** database service.
   - **GitHub Repo** web service (Railway automatically detects `Dockerfile` and `railway.toml`).
3. In the web service's **Variables**, set:
   - `FLASK_ENV=production`
   - `FLASK_DEBUG=false`
   - `SESSION_COOKIE_SECURE=true`
   - `AUTO_INIT_DB=true`
   - `SEED_DEMO_DATA=true` *(set to `false` after initial setup if desired, or change default passwords immediately)*
   - `SECRET_KEY=<your-generated-secret>`
   - `BIOMETRIC_ENCRYPTION_KEY=<your-generated-fernet-key>`
   - `MYSQL_URL=${{MySQL.MYSQL_URL}}` *(reference the Railway MySQL service variable)*
4. Railway builds the Docker image (pre-downloading `buffalo_l` + `liveness.onnx` during build), runs `/api/health`, and gives you a public **`https://...up.railway.app`** URL with full webcam support.
5. **Recommended:** Mount a persistent Railway Volume at `/app/static/uploads/profiles` so student profile photos persist across deployments.

---

## Option B: Deploy on Render + Managed MySQL (Aiven / TiDB Cloud)

1. Push the repository to **GitHub**.
2. Create a free or managed **MySQL 8.0** database (for example on Aiven or TiDB Cloud) and copy its `mysql://...` connection URI.
3. On **Render**, click **New -> Blueprint** (uses `render.yaml`) or **New -> Web Service -> Docker**.
4. Set `MYSQL_URL` (and `MYSQL_SSL_REQUIRED=true` if your MySQL host requires TLS) plus `SECRET_KEY` and `BIOMETRIC_ENCRYPTION_KEY`.
5. Note: InsightFace + ONNX Runtime requires at least **1 GB–2 GB RAM** on the container instance for smooth live recognition.

---

## Option C: Self-Host Anywhere with Docker Compose (VPS / AWS EC2 / Local)

```bash
cp .env.example .env
# Edit .env and set strong MYSQL_PASSWORD, SECRET_KEY, and BIOMETRIC_ENCRYPTION_KEY
docker compose up -d --build
```

Put **Nginx** or **Caddy** (with automatic Let's Encrypt HTTPS) in front of `http://127.0.0.1:5000` so browsers allow webcam access (`getUserMedia`) from any device.
