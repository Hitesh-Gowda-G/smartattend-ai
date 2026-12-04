"""Face enrollment and live multi-face recognition REST API endpoints."""

from __future__ import annotations

import time
from datetime import datetime

from flask import Blueprint, jsonify, request

from backend.security import current_user, log_audit, role_required
from backend.services.attendance_service import get_session_detail, mark_face_attendance
from backend.services.biometric_service import (
    delete_student_biometrics,
    enroll_student_faces,
    load_active_gallery,
    validate_enrollment_sample,
)
from config.settings import Config
from database.db import get_system_setting
from ml.face_engine import face_engine
from ml.quality import decode_base64_image

face_bp = Blueprint("face_api", __name__)


@face_bp.post("/api/face/warmup")
@role_required("FACULTY", "ADMIN")
def api_warmup_models() -> object:
    """Preload InsightFace ONNX models and warm gallery cache before webcam capture."""
    info = face_engine.warmup()
    gallery = load_active_gallery()
    info["enrolled_students"] = len(gallery)
    return jsonify(info)


@face_bp.post("/api/face/validate-sample")
@role_required("ADMIN")
def api_validate_sample() -> object:
    data = request.get_json(silent=True) or {}
    image_b64 = data.get("image")
    student_id = data.get("student_id", "preview")
    if not image_b64:
        return jsonify({"valid": False, "error": "No image provided."}), 400
    try:
        res = validate_enrollment_sample(image_b64, stream_prefix=f"enroll_preview_{student_id}")
        return jsonify(res)
    except ValueError as exc:
        return jsonify({"valid": False, "error": str(exc)}), 400


@face_bp.post("/api/face/enroll")
@role_required("ADMIN")
def api_enroll_faces() -> object:
    user = current_user()
    data = request.get_json(silent=True) or {}
    student_id = data.get("student_id")
    frames = data.get("frames") or []
    consent = bool(data.get("consent"))
    replace_existing = bool(data.get("replace_existing"))

    if not student_id:
        return jsonify({"error": "student_id is required."}), 400

    try:
        result = enroll_student_faces(
            student_id=int(student_id),
            frames_b64=list(frames),
            consent_given=consent,
            replace_existing=replace_existing,
            actor_user_id=user["id"],
            actor_role=user["role"],
        )
        return jsonify({"message": "Facial biometric enrollment completed.", "result": result}), 201
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@face_bp.delete("/api/face/student/<int:student_id>")
@role_required("ADMIN")
def api_delete_biometrics(student_id: int) -> object:
    user = current_user()
    try:
        deleted = delete_student_biometrics(student_id, user["id"], user["role"])
        return jsonify({"message": f"Deleted {deleted} biometric template(s).", "deleted": deleted})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 404


@face_bp.post("/api/face/recognize-frame")
@role_required("FACULTY", "ADMIN")
def api_recognize_frame() -> object:
    """Process a live webcam frame for multi-face tracking, liveness gating, matching, and attendance."""
    t0 = time.perf_counter()
    user = current_user()
    data = request.get_json(silent=True) or {}
    session_id = data.get("session_id")
    image_b64 = data.get("image")
    require_temporal = bool(data.get("require_temporal", True))

    if not session_id or not image_b64:
        return jsonify({"error": "session_id and image are required."}), 400

    try:
        sess = get_session_detail(int(session_id))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 404

    if user["role"] == "FACULTY" and sess["faculty_id"] != user.get("faculty_id"):
        return jsonify({"error": "You do not own this attendance session."}), 403
    if sess["status"] != "ACTIVE":
        return jsonify({"error": "Attendance session is closed."}), 400

    try:
        img_bgr = decode_base64_image(image_b64)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    sim_threshold = float(
        get_system_setting("face_similarity_threshold", str(Config.FACE_SIMILARITY_THRESHOLD))
    )
    min_liveness = float(
        get_system_setting("liveness_min_score", str(Config.LIVENESS_MIN_SCORE))
    )

    detected_faces = face_engine.analyze_image(
        img_bgr,
        stream_prefix=f"session_{session_id}",
        require_temporal_liveness=require_temporal,
        min_liveness_score=min_liveness,
    )

    img_h, img_w = img_bgr.shape[:2]
    now_str = datetime.now().strftime("%H:%M:%S")
    if not detected_faces:
        return jsonify(
            {
                "frame_width": img_w,
                "frame_height": img_h,
                "faces_detected": 0,
                "threshold": sim_threshold,
                "inference_ms": round((time.perf_counter() - t0) * 1000.0, 1),
                "results": [],
                "timestamp": now_str,
            }
        )

    gallery = load_active_gallery()
    face_results: list[dict] = []

    for face in detected_faces:
        liveness_dict = face.liveness.to_dict()
        kps_list = face.kps.tolist() if face.kps is not None else None

        # Separate security component gate: refuse matching/marking if spoof suspected or pending motion
        if face.liveness.status == "PENDING_MOTION":
            face_results.append(
                {
                    "track_id": face.track_id,
                    "bbox": list(face.bbox),
                    "kps": kps_list,
                    "recognition_status": "VERIFYING_LIVENESS",
                    "liveness": liveness_dict,
                    "similarity_score": None,
                    "threshold": sim_threshold,
                    "student": None,
                    "time": now_str,
                    "message": "Hold naturally for temporal liveness verification...",
                }
            )
            continue

        if not face.liveness.is_live:
            log_audit(
                action="SPOOF_ATTEMPT_BLOCKED",
                target_table="attendance_sessions",
                target_id=session_id,
                new_value={"liveness": liveness_dict, "track_id": face.track_id},
                reason="; ".join(face.liveness.reasons) or "Liveness check failed",
            )
            face_results.append(
                {
                    "track_id": face.track_id,
                    "bbox": list(face.bbox),
                    "kps": kps_list,
                    "recognition_status": "SPOOF_SUSPECTED",
                    "liveness": liveness_dict,
                    "similarity_score": None,
                    "threshold": sim_threshold,
                    "student": None,
                    "time": now_str,
                    "message": "; ".join(face.liveness.reasons) or "Anti-spoofing liveness check failed.",
                }
            )
            continue

        match = face_engine.match_embedding(face.embedding, gallery, threshold=sim_threshold)
        if not match["matched"] or not match["student"]:
            face_results.append(
                {
                    "track_id": face.track_id,
                    "bbox": list(face.bbox),
                    "kps": kps_list,
                    "recognition_status": "UNKNOWN_PERSON",
                    "liveness": liveness_dict,
                    "similarity_score": match["best_similarity"],
                    "threshold": sim_threshold,
                    "student": None,
                    "time": now_str,
                    "message": "Unknown face (below configured similarity threshold).",
                }
            )
            continue

        matched_stu = match["student"]
        att_res = mark_face_attendance(
            session_id=int(session_id),
            student_id=matched_stu["student_id"],
            similarity_score=match["best_similarity"],
            liveness_passed=True,
        )
        face_results.append(
            {
                "track_id": face.track_id,
                "bbox": list(face.bbox),
                "kps": kps_list,
                "recognition_status": att_res["status"],
                "liveness": liveness_dict,
                "similarity_score": match["best_similarity"],
                "threshold": sim_threshold,
                "student": {
                    "id": matched_stu["student_id"],
                    "usn": matched_stu["usn"],
                    "full_name": matched_stu["full_name"],
                    "department_code": matched_stu["department_code"],
                    "department_name": matched_stu["department_name"],
                    "profile_photo_path": matched_stu["profile_photo_path"],
                },
                "time": att_res.get("marked_time", now_str),
                "message": att_res.get("message", ""),
            }
        )

    return jsonify(
        {
            "frame_width": img_w,
            "frame_height": img_h,
            "faces_detected": len(detected_faces),
            "threshold": sim_threshold,
            "inference_ms": round((time.perf_counter() - t0) * 1000.0, 1),
            "results": face_results,
            "timestamp": now_str,
        }
    )
