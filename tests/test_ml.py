"""Unit tests for ML quality, anti-spoofing liveness, biometric encryption, and matching."""

from __future__ import annotations

import base64
import cv2
import numpy as np

from backend.security import decrypt_embedding, encrypt_embedding
from ml.face_engine import face_engine
from ml.liveness import LivenessDetector
from ml.quality import assess_face_quality, decode_base64_image


def _encode_bgr_to_data_url(img: np.ndarray) -> str:
    ok, buf = cv2.imencode(".jpg", img)
    assert ok
    b64 = base64.b64encode(buf.tobytes()).decode("ascii")
    return f"data:image/jpeg;base64,{b64}"


def test_decode_base64_image_roundtrip():
    img = np.full((120, 160, 3), 128, dtype=np.uint8)
    data_url = _encode_bgr_to_data_url(img)
    decoded = decode_base64_image(data_url)
    assert decoded.shape == (120, 160, 3)


def test_assess_face_quality_rejects_small_and_blurry():
    img = np.full((240, 240, 3), 130, dtype=np.uint8)
    res = assess_face_quality(img, (10, 10, 45, 45))
    assert not res["passed"]
    assert any("too small" in msg.lower() for msg in res["issues"])
    assert any("blurry" in msg.lower() for msg in res["issues"])


def test_assess_face_quality_accepts_sharp_well_lit_face():
    rng = np.random.default_rng(42)
    img = rng.integers(65, 195, size=(240, 240, 3), dtype=np.uint8)
    kps = np.array([[85, 95], [155, 95], [120, 130], [95, 165], [145, 165]], dtype=np.float32)
    res = assess_face_quality(img, (50, 50, 190, 190), kps=kps)
    assert res["passed"] is True
    assert res["quality_score"] > 0.5


def test_liveness_detects_static_frozen_replay():
    detector = LivenessDetector(min_score=0.55)
    rng = np.random.default_rng(7)
    frame = rng.integers(60, 200, size=(240, 240, 3), dtype=np.uint8)
    bbox = (40, 40, 200, 200)
    kps = np.array([[85, 95], [155, 95], [120, 130], [95, 165], [145, 165]], dtype=np.float32)

    r1 = detector.check(frame, bbox, kps=kps, stream_key="static_test", require_temporal=True)
    assert r1.status == "PENDING_MOTION"
    assert not r1.is_live

    # Identical frozen frames simulate a static photo / frozen replay
    r2 = detector.check(frame.copy(), bbox, kps=kps, stream_key="static_test", require_temporal=True)
    assert not r2.is_live
    assert r2.status == "SPOOF_SUSPECTED"
    assert any("static/frozen" in r.lower() for r in r2.reasons)


def test_liveness_detects_screen_glare_spoof():
    detector = LivenessDetector(min_score=0.55)
    frame = np.full((240, 240, 3), 120, dtype=np.uint8)
    # Intense white specular glare patch typical of glass screen reflection
    frame[60:150, 60:170] = 254
    res = detector.check(frame, (40, 40, 200, 200), require_temporal=False)
    assert not res.is_live
    assert res.status == "SPOOF_SUSPECTED"


def test_liveness_passes_natural_micro_motion():
    detector = LivenessDetector(min_score=0.50)
    rng = np.random.default_rng(123)
    base = rng.integers(55, 195, size=(240, 240, 3), dtype=np.uint8)
    # Give natural skin-toned region variation without glare
    base[:, :, 2] = np.clip(base[:, :, 2].astype(np.int16) + 25, 0, 255).astype(np.uint8)
    bbox = (40, 40, 200, 200)
    kps1 = np.array([[85, 95], [155, 95], [120, 130], [95, 165], [145, 165]], dtype=np.float32)
    kps2 = np.array([[86, 96], [156, 95], [122, 131], [96, 166], [146, 165]], dtype=np.float32)

    detector.check(base, bbox, kps=kps1, stream_key="live_test", require_temporal=True)
    # Slight natural micro-motion in frame 2
    frame2 = np.clip(base.astype(np.int16) + rng.integers(-6, 7, size=base.shape), 0, 255).astype(np.uint8)
    r2 = detector.check(frame2, bbox, kps=kps2, stream_key="live_test", require_temporal=True)
    assert r2.temporal_verified is True
    assert r2.temporal_score > 0.7


def test_embedding_encryption_and_matching():
    v1 = np.random.default_rng(1).normal(size=512).astype(np.float32)
    v1 /= np.linalg.norm(v1)
    v2 = np.random.default_rng(2).normal(size=512).astype(np.float32)
    v2 /= np.linalg.norm(v2)

    enc = encrypt_embedding(v1)
    dec = decrypt_embedding(enc, expected_dim=512)
    assert np.allclose(v1, dec, atol=1e-5)

    gallery = [
        {"student_id": 1, "usn": "1SI23CS001", "full_name": "Aarav", "vectors": [dec], "centroid": dec}
    ]
    matched = face_engine.match_embedding(v1, gallery, threshold=0.45)
    assert matched["matched"] is True
    assert matched["student"]["usn"] == "1SI23CS001"
    assert matched["best_similarity"] > 0.99

    unknown = face_engine.match_embedding(v2, gallery, threshold=0.45)
    assert unknown["matched"] is False
    assert unknown["student"] is None


def test_insightface_model_loads_and_runs_inference():
    warm = face_engine.warmup()
    assert warm["ready"] is True
    assert "detection" in warm["models"]
    assert "recognition" in warm["models"]
    blank = np.zeros((320, 320, 3), dtype=np.uint8)
    faces = face_engine.analyze_image(blank, stream_prefix="smoke")
    assert faces == []


def test_spatial_face_tracker_preserves_ids_when_order_flips():
    tids_1 = face_engine.tracker.assign("trk_test", [(20, 20, 120, 140), (300, 20, 400, 140)])
    assert tids_1 == [1, 2]
    # Faces listed in reverse order on next frame with slight movement
    tids_2 = face_engine.tracker.assign("trk_test", [(305, 22, 405, 142), (24, 18, 124, 138)])
    assert tids_2 == [2, 1]


