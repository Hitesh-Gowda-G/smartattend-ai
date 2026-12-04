# SmartAttend AI — Intelligent Face Recognition Attendance Management System

SmartAttend AI is a full-stack web application for automated biometric attendance management built with **Python (Flask)**, **MySQL**, **InsightFace + OpenCV**, **Bootstrap 5**, and **Chart.js**.

---

## Key Features

- **Role-Based Dashboards**: Separate authenticated portals for **Admin**, **Faculty**, and **Student** users.
- **InsightFace Biometric Pipeline**:
  - Multi-face detection (`buffalo_l` SCRFD) and 512-D L2-normalized ArcFace embeddings.
  - Configurable cosine similarity threshold (`FACE_SIMILARITY_THRESHOLD`, never presented as a calibrated probability).
  - Unknown-person detection and duplicate enrollment guard across USNs.
  - Encrypted biometric storage (`Fernet` AES-128-CBC + HMAC) with zero raw enrollment sample retention.
- **Separate Anti-Spoofing Liveness Component (`ml/liveness.py`)**:
  - Texture & 2D FFT frequency analysis (printed photo & screen moiré detection).
  - Specular glare, backlit blue cast, and rectangular bezel detection.
  - Temporal multi-frame micro-motion & landmark consistency verification + InsightFace neural liveness addon (`addons=['liveness']`).
- **Attendance & Audit Integrity**:
  - `UNIQUE(session_id, student_id)` constraint preventing duplicate marks per session.
  - Manual attendance corrections require a reason and are recorded in `audit_logs`.
  - Student low-attendance (< 75%) alerts and self-service biometric consent revocation.
- **Reports & Analytics**:
  - Chart.js dashboards (daily, weekly, monthly, subject-wise, department-wise, present vs absent, <75% alerts, session trends).
  - Styled **Excel (`.xlsx`)** via Pandas/OpenPyXL and **PDF (`.pdf`)** via ReportLab.

---

## Project Structure

```
├── app.py                     # Flask application factory & entry point
├── config/
│   └── settings.py            # Environment, DB, ML & security thresholds
├── database/
│   ├── schema.sql             # Relational MySQL schema (12 tables)
│   ├── db.py                  # Parameterized PyMySQL context & query helpers
│   └── init_db.py             # Schema initializer & reference data seeder
├── ml/
│   ├── face_engine.py         # InsightFace FaceAnalysis wrapper & cosine matching
│   ├── liveness.py            # Independent multi-signal anti-spoofing detector
│   └── quality.py             # Image decoding, blur/brightness/alignment checks
├── backend/
│   ├── security.py            # Password hashing, Fernet encryption, RBAC, audit logs
│   ├── validators.py          # Server-side input validation
│   ├── reports.py             # Excel & PDF report generators
│   └── services/
│       ├── attendance_service.py
│       ├── biometric_service.py
│       └── analytics_service.py
├── api/                       # Flask blueprints (auth, admin, faculty, student, face, analytics, reports)
├── templates/                 # Responsive Bootstrap 5 Jinja2 templates
├── static/                    # CSS, JS controllers, and profile photo uploads
└── tests/                     # Pytest test suite (ML, reports, security, DB integration)
```

---

## Setup & Installation

### 1. Prerequisites
- Python 3.10+ (verified on Python 3.13.5)
- MySQL Server 8.0+
- Webcam (for live enrollment and live attendance capture)

### 2. Configure Virtual Environment & Dependencies
```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
```

### 3. Configure Environment Variables
Copy `.env.example` to `.env` and set your MySQL credentials:
```powershell
Copy-Item .env.example .env
```
Edit `.env`:
```env
MYSQL_HOST=127.0.0.1
MYSQL_PORT=3306
MYSQL_USER=root
MYSQL_PASSWORD=your_mysql_password
MYSQL_DATABASE=smartattend_ai
```

### 4. Initialize MySQL Database & Seed Starter Entities
If you are using the project-local MySQL 8.0 instance on port `3307`, start it first in a separate terminal:
```powershell
.\start_mysql_local.ps1
```
Then initialize the schema and starter accounts:
```powershell
.\.venv\Scripts\python.exe -m database.init_db --seed
```
> Note: `--seed` creates initial departments, classes, subjects, Admin/Faculty/Student accounts, and system settings. No fake attendance records are seeded.

### 5. Run the Application
```powershell
.\.venv\Scripts\python.exe app.py
```
Open `http://127.0.0.1:5000` in your browser.

### Default Seeded Demo Credentials
- **Admin**: `admin` / `Admin@123`
- **Faculty**: `faculty1` / `Faculty@123`
- **Student**: `1SI23CS001` / `Student@123`

### 6. Run Tests
```powershell
.\.venv\Scripts\python.exe -m pytest -v
```
