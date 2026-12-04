"""Image decoding and facial image quality assessment utilities."""

from __future__ import annotations

import base64
from typing import Any, Optional

import cv2
import numpy as np

from config.settings import Config


def decode_base64_image(data: str) -> np.ndarray:
    """Decode a base64 image string (with or without data URL prefix) to BGR ndarray."""
    if not data or not isinstance(data, str):
        raise ValueError("Empty image payload.")
    encoded = data.split(",", 1)[1] if "," in data else data
    try:
        raw_bytes = base64.b64decode(encoded, validate=True)
    except Exception as exc:
        raise ValueError("Invalid base64 image encoding.") from exc
    if not raw_bytes or len(raw_bytes) > Config.MAX_CONTENT_LENGTH:
        raise ValueError("Image payload empty or exceeds size limit.")
    arr = np.frombuffer(raw_bytes, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None or img.size == 0:
        raise ValueError("Could not decode image bytes.")
    return img


def assess_face_quality(
    image_bgr: np.ndarray,
    bbox: tuple[int, int, int, int],
    kps: Optional[np.ndarray] = None,
) -> dict[str, Any]:
    """Evaluate face resolution, sharpness, illumination, contrast, and alignment."""
    h_img, w_img = image_bgr.shape[:2]
    x1, y1, x2, y2 = [int(v) for v in bbox]
    x1 = max(0, x1)
    y1 = max(0, y1)
    x2 = min(w_img, x2)
    y2 = min(h_img, y2)

    face_w = max(0, x2 - x1)
    face_h = max(0, y2 - y1)
    min_dim = min(face_w, face_h)
    issues: list[str] = []

    if min_dim < Config.MIN_FACE_SIZE_PX:
        issues.append(
            f"Face too small ({min_dim}px < {Config.MIN_FACE_SIZE_PX}px). Move closer to camera."
        )

    roi = image_bgr[y1:y2, x1:x2]
    if roi.size == 0:
        return {
            "passed": False,
            "quality_score": 0.0,
            "blur_variance": 0.0,
            "brightness": 0.0,
            "contrast": 0.0,
            "face_size": 0,
            "issues": ["Invalid face bounding box."],
        }

    gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    blur_var = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    brightness = float(np.mean(gray))
    contrast = float(np.std(gray))

    if blur_var < Config.MIN_BLUR_LAPLACIAN:
        issues.append(
            f"Image too blurry (sharpness={blur_var:.1f} < {Config.MIN_BLUR_LAPLACIAN:.1f}). Hold steady."
        )
    if brightness < 45.0:
        issues.append("Lighting too dark. Improve front illumination.")
    elif brightness > 225.0:
        issues.append("Image overexposed. Reduce direct glare.")
    if contrast < 18.0:
        issues.append("Low facial contrast detected.")

    alignment_score = 1.0
    if kps is not None and len(kps) >= 3:
        left_eye, right_eye, nose = kps[0], kps[1], kps[2]
        dx = float(right_eye[0] - left_eye[0])
        dy = float(right_eye[1] - left_eye[1])
        eye_dist = max(1.0, float(np.hypot(dx, dy)))
        tilt_ratio = abs(dy) / eye_dist
        eye_mid_x = 0.5 * (float(left_eye[0]) + float(right_eye[0]))
        yaw_offset = abs(float(nose[0]) - eye_mid_x) / eye_dist
        if tilt_ratio > 0.35:
            issues.append("Head tilt too steep. Keep face level.")
        if yaw_offset > 0.45:
            issues.append("Face turned too far sideways. Look toward the camera.")
        alignment_score = max(0.0, 1.0 - 0.8 * tilt_ratio - 0.7 * yaw_offset)

    sharpness_norm = min(1.0, blur_var / max(1.0, Config.MIN_BLUR_LAPLACIAN * 2.5))
    size_norm = min(1.0, min_dim / max(1.0, Config.MIN_FACE_SIZE_PX * 2.0))
    bright_norm = max(0.0, 1.0 - abs(brightness - 130.0) / 110.0)
    quality_score = round(
        float(0.40 * sharpness_norm + 0.25 * size_norm + 0.20 * bright_norm + 0.15 * alignment_score),
        4,
    )

    return {
        "passed": len(issues) == 0,
        "quality_score": quality_score,
        "blur_variance": round(blur_var, 2),
        "brightness": round(brightness, 2),
        "contrast": round(contrast, 2),
        "face_size": min_dim,
        "issues": issues,
    }
