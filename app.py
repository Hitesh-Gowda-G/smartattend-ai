"""SmartAttend AI - Main Flask Application Entry Point."""

from __future__ import annotations

import logging
import threading

from flask import Flask, jsonify, render_template, request
from flask_wtf.csrf import CSRFError, CSRFProtect
from werkzeug.middleware.proxy_fix import ProxyFix

from api.admin_routes import admin_bp
from api.analytics_routes import analytics_bp
from api.auth_routes import auth_bp
from api.face_routes import face_bp
from api.faculty_routes import faculty_bp
from api.report_routes import report_bp
from api.student_routes import student_bp
from config.settings import Config

csrf = CSRFProtect()
logger = logging.getLogger(__name__)
_db_init_lock = threading.Lock()
_db_initialized = False


def _ensure_db_initialized() -> None:
    global _db_initialized
    if _db_initialized or not Config.AUTO_INIT_DB:
        return
    with _db_init_lock:
        if _db_initialized:
            return
        try:
            from database.init_db import init_schema, seed_reference_data

            init_schema()
            if Config.SEED_DEMO_DATA:
                seed_reference_data()
            _db_initialized = True
        except Exception as exc:
            logger.warning("Deferred DB initialization failed: %s", exc)


def create_app(test_config: dict | None = None) -> Flask:
    """Application factory for SmartAttend AI."""
    app = Flask(
        __name__,
        template_folder="templates",
        static_folder="static",
    )
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)

    # Support reverse proxies (Railway, Render, Nginx, Cloudflare) for HTTPS & client IPs
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_port=1)  # type: ignore[method-assign]

    Config.UPLOAD_PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    csrf.init_app(app)

    if Config.AUTO_INIT_DB and not app.config.get("TESTING"):
        _ensure_db_initialized()

    app.register_blueprint(auth_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(faculty_bp)
    app.register_blueprint(student_bp)
    app.register_blueprint(face_bp)
    app.register_blueprint(analytics_bp)
    app.register_blueprint(report_bp)

    @app.before_request
    def ensure_db_before_request() -> None:
        if (
            Config.AUTO_INIT_DB
            and not _db_initialized
            and not app.config.get("TESTING")
            and request.path != "/api/health"
        ):
            _ensure_db_initialized()

    @app.after_request
    def add_no_cache_for_html(response):
        if response.mimetype == "text/html":
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        return response

    @app.get("/api/health")
    def health_check() -> object:
        return jsonify({"status": "ok", "service": "SmartAttend AI"})

    @app.errorhandler(CSRFError)
    def handle_csrf_error(exc: CSRFError) -> object:
        if request.path.startswith("/api/"):
            return jsonify({"error": f"CSRF validation failed: {exc.description}"}), 400
        return render_template("login.html"), 400

    @app.errorhandler(403)
    def handle_forbidden(exc: Exception) -> object:
        if request.path.startswith("/api/"):
            return jsonify({"error": "Forbidden"}), 403
        return "403 Forbidden - Insufficient permissions", 403

    @app.errorhandler(404)
    def handle_not_found(exc: Exception) -> object:
        if request.path.startswith("/api/"):
            return jsonify({"error": "Resource not found"}), 404
        return "404 Not Found", 404

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host=Config.APP_HOST, port=Config.APP_PORT, debug=Config.FLASK_DEBUG)
