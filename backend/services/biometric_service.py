"""Biometric enrollment, in-memory gallery cache, duplicate identity prevention, and deletion."""

from __future__ import annotations

import threading
import time
from datetime import datetime
from typing import Any, Optional

import numpy as np

from backend.security import decrypt_embedding, encrypt_embedding, log_audit
from config.settings import Config
from database.db import db_cursor, execute_query, get_system_setting
from ml.face_engine import face_engine
from ml.quality import decode_base64_image

_CACHE_LOCK = threading.Lock()
_GALLERY_CACHE: dict[str, Any] = {
    "entries": None,
    "loaded_at": 0.0,
    "ttl_sec": 60.0,
}


def invalidate_gallery_cache() -> None:
    """Clear the cached decrypted biometric gallery after any enrollment/student change."""
    with _CACHE_LOCK:
        _GALLERY_CACHE["entries"] = None
        _GALLERY_CACHE["loaded_at"] = 0.0


def load_active_gallery(exclude_student_id: Optional[int] = None) -> list[dict[str, Any]]:
    """Return active student biometric templates (cached in RAM when exclude_student_id is None)."""
    now = time.monotonic()
    if exclude_student_id is None:
        with _CACHE_LOCK:
            cached = _GALLERY_CACHE["entries"]
            if cached is not None and (now - _GALLERY_CACHE["loaded_at"]) < _GALLERY_CACHE["ttl_sec"]:
                return cached

    rows = execute_query(
        """
        SELECT
            fe.student_id,
            st.usn,
            st.full_name,
            st.profile_photo_path,
            d.code AS department_code,
            d.name AS department_name,
            fe.encrypted_embedding,
            fe.embedding_dim
        FROM face_embeddings fe
        JOIN students st ON st.id = fe.student_id
        JOIN departments d ON d.id = st.department_id
        WHERE fe.is_active = 1 AND st.face_enrolled = 1
        ORDER BY fe.student_id, fe.sample_index
        """,
        fetch_all=True,
    ) or []

    grouped: dict[int, dict[str, Any]] = {}
    for row in rows:
        sid = int(row["student_id"])
        if exclude_student_id and sid == exclude_student_id:
            continue
        vec = decrypt_embedding(row["encrypted_embedding"], expected_dim=int(row["embedding_dim"]))
        if sid not in grouped:
            grouped[sid] = {
                "student_id": sid,
                "usn": row["usn"],
                "full_name": row["full_name"],
                "profile_photo_path": row["profile_photo_path"],
                "department_code": row["department_code"],
                "department_name": row["department_name"],
                "vectors": [],
            }
        grouped[sid]["vectors"].append(vec)

    for entry in grouped.values():
        mat = np.stack(entry["vectors"], axis=0).astype(np.float32)
        entry["vector_matrix"] = mat
        centroid = np.mean(mat, axis=0)
        norm = float(np.linalg.norm(centroid))
        entry["centroid"] = (centroid / norm) if norm > 0 else centroid

    entries = list(grouped.values())
    if exclude_student_id is None:
        with _CACHE_LOCK:
            _GALLERY_CACHE["entries"] = entries
            _GALLERY_CACHE["loaded_at"] = now
    return entries


def validate_enrollment_sample(image_data: str, stream_prefix: str = "enroll") -> dict[str, Any]:
    """Validate a single webcam frame for face count, image quality, and liveness."""
    img = decode_base64_image(image_data)
    img_h, img_w = img.shape[:2]
    min_live = float(get_system_setting("liveness_min_score", str(Config.LIVENESS_MIN_SCORE)))
    faces = face_engine.analyze_image(
        img,
        stream_prefix=stream_prefix,
        require_temporal_liveness=False,
        min_liveness_score=min_live,
    )

    if len(faces) == 0:
        return {
            "valid": False,
            "error": "No face detected. Ensure your face is centered and well-lit.",
            "faces_count": 0,
            "frame_width": img_w,
            "frame_height": img_h,
        }
    if len(faces) > 1:
        return {
            "valid": False,
            "error": f"Multiple faces ({len(faces)}) detected. Only one person may be in frame during enrollment.",
            "faces_count": len(faces),
            "frame_width": img_w,
            "frame_height": img_h,
        }

    face = faces[0]
    kps_list = face.kps.tolist() if face.kps is not None else None
    if not face.quality["passed"]:
        return {
            "valid": False,
            "error": "; ".join(face.quality["issues"]),
            "quality": face.quality,
            "liveness": face.liveness.to_dict(),
            "bbox": list(face.bbox),
            "kps": kps_list,
            "faces_count": 1,
            "frame_width": img_w,
            "frame_height": img_h,
        }
    if not face.liveness.is_live:
        return {
            "valid": False,
            "error": "Liveness check failed: " + ("; ".join(face.liveness.reasons) or "Possible photo/screen replay."),
            "quality": face.quality,
            "liveness": face.liveness.to_dict(),
            "bbox": list(face.bbox),
            "kps": kps_list,
            "faces_count": 1,
            "frame_width": img_w,
            "frame_height": img_h,
        }
    if face.embedding is None:
        return {
            "valid": False,
            "error": "Could not extract facial embedding.",
            "faces_count": 1,
            "frame_width": img_w,
            "frame_height": img_h,
        }

    return {
        "valid": True,
        "faces_count": 1,
        "frame_width": img_w,
        "frame_height": img_h,
        "bbox": list(face.bbox),
        "kps": kps_list,
        "quality": face.quality,
        "liveness": face.liveness.to_dict(),
    }


def enroll_student_faces(
    student_id: int,
    frames_b64: list[str],
    consent_given: bool,
    replace_existing: bool,
    actor_user_id: int,
    actor_role: str,
) -> dict[str, Any]:
    """Enroll multiple validated face samples into encrypted MySQL biometric storage."""
    if not consent_given:
        raise ValueError("Explicit student biometric consent is required before enrollment.")
    if not frames_b64 or len(frames_b64) < 3:
        raise ValueError("At least 3 validated face samples are required for reliable enrollment.")

    student = execute_query(
        "SELECT id, usn, full_name, face_enrolled FROM students WHERE id = %s",
        (student_id,),
        fetch_one=True,
    )
    if not student:
        raise ValueError("Student not found.")

    if student["face_enrolled"] and not replace_existing:
        raise ValueError(
            f"Student {student['usn']} already has enrolled biometrics. Check 'Replace existing templates' to re-enroll."
        )

    min_live = float(get_system_setting("liveness_min_score", str(Config.LIVENESS_MIN_SCORE)))
    dup_thresh = float(
        get_system_setting("duplicate_enrollment_threshold", str(Config.DUPLICATE_ENROLLMENT_THRESHOLD))
    )

    extracted: list[tuple[np.ndarray, float, float]] = []
    for idx, b64 in enumerate(frames_b64, start=1):
        img = decode_base64_image(b64)
        faces = face_engine.analyze_image(
            img,
            stream_prefix=f"enroll_{student_id}",
            require_temporal_liveness=False,
            min_liveness_score=min_live,
        )
        if len(faces) != 1:
            raise ValueError(f"Sample {idx}: expected exactly 1 face, found {len(faces)}.")
        f = faces[0]
        if not f.quality["passed"]:
            raise ValueError(f"Sample {idx} quality rejected: {'; '.join(f.quality['issues'])}")
        if not f.liveness.is_live:
            raise ValueError(
                f"Sample {idx} liveness rejected: {'; '.join(f.liveness.reasons) or 'Anti-spoof gate failed.'}"
            )
        if f.embedding is None:
            raise ValueError(f"Sample {idx}: failed to extract embedding.")
        extracted.append((f.embedding, float(f.quality["quality_score"]), float(f.liveness.liveness_score)))

    sample_vecs = [e[0] for e in extracted]
    centroid = np.mean(np.stack(sample_vecs, axis=0), axis=0)
    norm = float(np.linalg.norm(centroid))
    if norm > 0:
        centroid = centroid / norm
    for idx, vec in enumerate(sample_vecs, start=1):
        if face_engine.cosine_similarity(vec, centroid) < 0.45:
            raise ValueError(f"Sample {idx} is inconsistent with other captured samples. Keep the same person in frame.")

    other_gallery = load_active_gallery(exclude_student_id=student_id)
    dup_match = face_engine.match_embedding(centroid, other_gallery, threshold=dup_thresh)
    if dup_match["matched"] and dup_match["student"]:
        other = dup_match["student"]
        raise ValueError(
            f"Duplicate biometric identity detected! Face closely matches existing student "
            f"{other['full_name']} ({other['usn']}, similarity={dup_match['best_similarity']:.3f})."
        )

    now = datetime.now()
    with db_cursor(commit=True) as cursor:
        if replace_existing:
            cursor.execute("DELETE FROM face_embeddings WHERE student_id = %s", (student_id,))

        for sample_idx, (vec, q_score, l_score) in enumerate(extracted, start=1):
            enc_blob = encrypt_embedding(vec)
            cursor.execute(
                """
                INSERT INTO face_embeddings
                    (student_id, usn, encrypted_embedding, embedding_dim, model_name,
                     sample_index, quality_score, liveness_score, is_active)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 1)
                """,
                (
                    student_id,
                    student["usn"],
                    enc_blob,
                    int(vec.size),
                    f"insightface_{Config.INSIGHTFACE_MODEL_NAME}",
                    sample_idx,
                    q_score,
                    l_score,
                ),
            )

        cursor.execute(
            """
            UPDATE students
            SET biometric_consent = 1,
                biometric_consent_at = %s,
                face_enrolled = 1
            WHERE id = %s
            """,
            (now, student_id),
        )

    invalidate_gallery_cache()
    log_audit(
        action="BIOMETRIC_ENROLLED",
        target_table="face_embeddings",
        target_id=student_id,
        new_value={"usn": student["usn"], "samples_stored": len(extracted), "replaced": replace_existing},
        actor_user_id=actor_user_id,
        actor_role=actor_role,
    )
    return {
        "student_id": student_id,
        "usn": student["usn"],
        "samples_stored": len(extracted),
        "avg_quality": round(sum(e[1] for e in extracted) / len(extracted), 4),
        "avg_liveness": round(sum(e[2] for e in extracted) / len(extracted), 4),
    }


def delete_student_biometrics(student_id: int, actor_user_id: int, actor_role: str) -> int:
    """Permanently purge all facial embeddings for a student."""
    student = execute_query("SELECT id, usn FROM students WHERE id = %s", (student_id,), fetch_one=True)
    if not student:
        raise ValueError("Student not found.")

    with db_cursor(commit=True) as cursor:
        cursor.execute("DELETE FROM face_embeddings WHERE student_id = %s", (student_id,))
        deleted = cursor.rowcount
        cursor.execute(
            "UPDATE students SET face_enrolled = 0, biometric_consent = 0, biometric_consent_at = NULL WHERE id = %s",
            (student_id,),
        )

    invalidate_gallery_cache()
    log_audit(
        action="BIOMETRIC_DELETED",
        target_table="face_embeddings",
        target_id=student_id,
        old_value={"usn": student["usn"], "deleted_templates": deleted},
        actor_user_id=actor_user_id,
        actor_role=actor_role,
    )
    return deleted
