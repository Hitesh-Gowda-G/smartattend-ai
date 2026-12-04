"""Analytics REST API endpoints for Chart.js visualizations."""

from __future__ import annotations

from flask import Blueprint, jsonify, request

from backend.security import role_required
from backend.services.analytics_service import get_admin_kpis, get_full_analytics

analytics_bp = Blueprint("analytics_api", __name__)


@analytics_bp.get("/api/analytics/overview")
@role_required("ADMIN", "FACULTY")
def analytics_overview() -> object:
    dept_id = request.args.get("department_id", type=int)
    subject_id = request.args.get("subject_id", type=int)
    data = get_full_analytics(department_id=dept_id, subject_id=subject_id)
    data["kpis"] = get_admin_kpis()
    return jsonify(data)
