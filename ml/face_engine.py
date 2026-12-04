"""InsightFace ML Engine for face detection, tracking, 512-D embedding extraction, and vectorized matching."""

from __future__ import annotations

import threading
import time
import warnings
from dataclasses import dataclass
from typing import Any, Optional

import cv2
import numpy as np

from config.settings import Config
from ml.liveness import LivenessDetector, LivenessResult
from ml.quality import assess_face_quality


@dataclass
class DetectedFacePayload:
    track_id: int
    bbox: tuple[int, int, int, int]
    det_score: float
    kps: Optional[np.ndarray]
    embedding: Optional[np.ndarray]
    quality: dict[str, Any]
    liveness: LivenessResult
    neural_liveness: Optional[dict[str, Any]] = None


def _bbox_iou(box_a: tuple[int, int, int, int], box_b: tuple[int, int, int, int]) -> float:
    ax1, ay1, ax2, ay2 = box_a
    bx1, by1, bx2, by2 = box_b
    ix1 = max(ax1, bx1)
    iy1 = max(ay1, by1)
    ix2 = min(ax2, bx2)
    iy2 = min(ay2, by2)
    iw = max(0, ix2 - ix1)
    ih = max(0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0:
        return 0.0
    area_a = max(1, (ax2 - ax1) * (ay2 - ay1))
    area_b = max(1, (bx2 - bx1) * (by2 - by1))
    return float(inter / (area_a + area_b - inter))


class _SpatialFaceTracker:
    """Assigns stable track IDs across consecutive frames using IoU + centroid proximity."""

    def __init__(self, ttl_sec: float = 10.0) -> None:
        self._ttl_sec = ttl_sec
        self._lock = threading.Lock()
        self._streams: dict[str, dict[str, Any]] = {}

    def assign(
        self, stream_prefix: Optional[str], boxes: list[tuple[int, int, int, int]]
    ) -> list[int]:
        if not stream_prefix:
            return list(range(len(boxes)))

        now = time.monotonic()
        with self._lock:
            # Prune stale streams
            expired = [k for k, v in self._streams.items() if (now - v["updated_at"]) > self._ttl_sec]
            for k in expired:
                del self._streams[k]

            state = self._streams.setdefault(
                stream_prefix, {"next_id": 1, "tracks": {}, "updated_at": now}
            )
            state["updated_at"] = now

            # Remove expired tracks inside stream
            active_tracks = {
                tid: info
                for tid, info in state["tracks"].items()
                if (now - info["last_seen"]) <= self._ttl_sec
            }

            assigned: list[int] = [-1] * len(boxes)
            used_tids: set[int] = set()

            # Greedy best-IoU / proximity matching
            candidates: list[tuple[float, int, int]] = []
            for b_idx, box in enumerate(boxes):
                cx = 0.5 * (box[0] + box[2])
                cy = 0.5 * (box[1] + box[3])
                diag = max(40.0, float(np.hypot(box[2] - box[0], box[3] - box[1])))
                for tid, tinfo in active_tracks.items():
                    iou = _bbox_iou(box, tinfo["bbox"])
                    tcx, tcy = tinfo["center"]
                    dist_norm = float(np.hypot(cx - tcx, cy - tcy)) / diag
                    score = iou + max(0.0, 0.5 * (1.0 - dist_norm))
                    if iou >= 0.20 or dist_norm <= 0.75:
                        candidates.append((score, b_idx, tid))

            candidates.sort(key=lambda item: item[0], reverse=True)
            for _, b_idx, tid in candidates:
                if assigned[b_idx] != -1 or tid in used_tids:
                    continue
                assigned[b_idx] = tid
                used_tids.add(tid)

            for b_idx, box in enumerate(boxes):
                if assigned[b_idx] == -1:
                    tid = state["next_id"]
                    state["next_id"] += 1
                    assigned[b_idx] = tid
                else:
                    tid = assigned[b_idx]
                active_tracks[tid] = {
                    "bbox": box,
                    "center": (0.5 * (box[0] + box[2]), 0.5 * (box[1] + box[3])),
                    "last_seen": now,
                }

            state["tracks"] = active_tracks
            return assigned


class FaceRecognitionEngine:
    """Thread-safe InsightFace wrapper paired with spatial tracking and separate LivenessDetector."""

    def __init__(self) -> None:
        self._init_lock = threading.Lock()
        self._infer_lock = threading.Lock()
        self._app: Any = None
        self.model_name = Config.INSIGHTFACE_MODEL_NAME
        self.liveness_detector = LivenessDetector()
        self.tracker = _SpatialFaceTracker(ttl_sec=12.0)

    def _ensure_loaded(self) -> Any:
        if self._app is not None:
            return self._app
        with self._init_lock:
            if self._app is not None:
                return self._app
            from insightface.app import FaceAnalysis

            Config.INSIGHTFACE_ROOT.mkdir(parents=True, exist_ok=True)
            try:
                app = FaceAnalysis(
                    name=self.model_name,
                    root=str(Config.INSIGHTFACE_ROOT),
                    allowed_modules=["detection", "recognition"],
                    addons=["liveness"],
                    liveness_mode="observe",
                    providers=["CPUExecutionProvider"],
                )
            except Exception:
                app = FaceAnalysis(
                    name=self.model_name,
                    root=str(Config.INSIGHTFACE_ROOT),
                    allowed_modules=["detection", "recognition"],
                    providers=["CPUExecutionProvider"],
                )
            app.prepare(ctx_id=-1, det_size=(640, 640), det_thresh=0.5)
            self._app = app
            return self._app

    def warmup(self) -> dict[str, Any]:
        """Preload InsightFace ONNX sessions so the first webcam frame has minimal latency."""
        t0 = time.perf_counter()
        app = self._ensure_loaded()
        return {
            "ready": True,
            "models": list(app.models.keys()),
            "addons": list(app.addons.keys()),
            "warmup_ms": round((time.perf_counter() - t0) * 1000.0, 1),
        }

    @staticmethod
    def _prepare_frame(image_bgr: np.ndarray, max_dim: int = 800) -> tuple[np.ndarray, float]:
        """Downscale overly large frames for faster inference while keeping aspect ratio."""
        h, w = image_bgr.shape[:2]
        longest = max(h, w)
        if longest <= max_dim:
            return image_bgr, 1.0
        scale = max_dim / float(longest)
        resized = cv2.resize(
            image_bgr,
            (int(round(w * scale)), int(round(h * scale))),
            interpolation=cv2.INTER_AREA,
        )
        return resized, scale

    def analyze_image(
        self,
        image_bgr: np.ndarray,
        *,
        stream_prefix: Optional[str] = None,
        require_temporal_liveness: bool = False,
        min_liveness_score: Optional[float] = None,
    ) -> list[DetectedFacePayload]:
        """Detect all faces in BGR image, track across frames, check quality + liveness, extract embeddings."""
        app = self._ensure_loaded()
        proc_img, scale = self._prepare_frame(image_bgr)
        inv_scale = 1.0 / scale

        with self._infer_lock:
            with warnings.catch_warnings():
                warnings.filterwarnings("ignore", category=FutureWarning, module="insightface")
                faces = app.get(proc_img)

        if not faces:
            return []

        eff_min_live = (
            min_liveness_score if min_liveness_score is not None else Config.LIVENESS_MIN_SCORE
        )

        # Map coordinates back to original frame dimensions
        orig_boxes: list[tuple[int, int, int, int]] = []
        orig_kps_list: list[Optional[np.ndarray]] = []
        for face in faces:
            x1, y1, x2, y2 = [int(round(float(v) * inv_scale)) for v in face.bbox[:4]]
            orig_boxes.append((x1, y1, x2, y2))
            raw_kps = getattr(face, "kps", None)
            orig_kps_list.append(
                (np.asarray(raw_kps, dtype=np.float32) * inv_scale) if raw_kps is not None else None
            )

        track_ids = self.tracker.assign(stream_prefix, orig_boxes)
        results: list[DetectedFacePayload] = []

        for idx, face in enumerate(faces):
            bbox = orig_boxes[idx]
            kps = orig_kps_list[idx]
            tid = track_ids[idx]
            quality = assess_face_quality(image_bgr, bbox, kps=kps)

            stream_key = f"{stream_prefix}:track_{tid}" if stream_prefix else None
            self.liveness_detector.min_score = eff_min_live
            heuristic_live = self.liveness_detector.check(
                image_bgr,
                bbox,
                kps=kps,
                stream_key=stream_key,
                require_temporal=require_temporal_liveness,
            )

            neural_live = getattr(face, "liveness", None)
            combined_live = self._merge_liveness(heuristic_live, neural_live, eff_min_live)

            emb = getattr(face, "normed_embedding", None)
            if emb is None and getattr(face, "embedding", None) is not None:
                raw = np.asarray(face.embedding, dtype=np.float32)
                norm = np.linalg.norm(raw)
                emb = (raw / norm) if norm > 0 else raw
            elif emb is not None:
                emb = np.asarray(emb, dtype=np.float32)

            results.append(
                DetectedFacePayload(
                    track_id=tid,
                    bbox=bbox,
                    det_score=float(getattr(face, "det_score", 0.0)),
                    kps=kps,
                    embedding=emb,
                    quality=quality,
                    liveness=combined_live,
                    neural_liveness=neural_live,
                )
            )
        return results

    @staticmethod
    def _merge_liveness(
        heuristic: LivenessResult,
        neural: Optional[dict[str, Any]],
        min_score: float,
    ) -> LivenessResult:
        """Fuse passive/temporal heuristic liveness with InsightFace ONNX liveness addon when available."""
        if not neural or neural.get("status") != "ok":
            return heuristic

        neural_score = float(neural.get("live_score", 0.0))
        reasons = list(heuristic.reasons)
        if not neural.get("is_live", False):
            reasons.append(f"Neural anti-spoof model flagged replay/photo risk (score={neural_score:.2f}).")

        if heuristic.status == "PENDING_MOTION":
            return LivenessResult(
                is_live=False,
                liveness_score=round(0.5 * heuristic.liveness_score + 0.5 * neural_score, 4),
                texture_score=heuristic.texture_score,
                reflection_score=heuristic.reflection_score,
                temporal_score=heuristic.temporal_score,
                temporal_verified=heuristic.temporal_verified,
                status="PENDING_MOTION",
                reasons=reasons,
            )

        fused_score = 0.55 * heuristic.liveness_score + 0.45 * neural_score
        is_live = heuristic.is_live and bool(neural.get("is_live", False)) and (fused_score >= min_score)
        return LivenessResult(
            is_live=is_live,
            liveness_score=round(fused_score, 4),
            texture_score=heuristic.texture_score,
            reflection_score=heuristic.reflection_score,
            temporal_score=heuristic.temporal_score,
            temporal_verified=heuristic.temporal_verified,
            status="LIVE" if is_live else "SPOOF_SUSPECTED",
            reasons=reasons,
        )

    @staticmethod
    def cosine_similarity(vec_a: np.ndarray, vec_b: np.ndarray) -> float:
        """Compute cosine similarity between two L2-normalized embedding vectors.

        Note: Cosine similarity is a geometric closeness metric in [-1, 1],
        NOT a calibrated posterior probability.
        """
        a = np.asarray(vec_a, dtype=np.float32).flatten()
        b = np.asarray(vec_b, dtype=np.float32).flatten()
        na = float(np.linalg.norm(a))
        nb = float(np.linalg.norm(b))
        if na == 0.0 or nb == 0.0:
            return 0.0
        return float(np.dot(a, b) / (na * nb))

    def match_embedding(
        self,
        probe_embedding: np.ndarray,
        enrolled_gallery: list[dict[str, Any]],
        threshold: float,
    ) -> dict[str, Any]:
        """Vectorized cosine similarity matching against decrypted enrolled student embeddings."""
        if not enrolled_gallery or probe_embedding is None:
            return {"matched": False, "best_similarity": 0.0, "threshold": threshold, "student": None}

        probe = np.asarray(probe_embedding, dtype=np.float32).flatten()
        p_norm = float(np.linalg.norm(probe))
        if p_norm == 0.0:
            return {"matched": False, "best_similarity": 0.0, "threshold": threshold, "student": None}
        probe = probe / p_norm

        best_student: Optional[dict[str, Any]] = None
        best_sim = -1.0

        # Use pre-stacked matrix per student when available for fast vectorized dot products
        for entry in enrolled_gallery:
            mat = entry.get("vector_matrix")
            if mat is None:
                vecs = entry.get("vectors") or []
                if not vecs:
                    continue
                mat = np.stack(vecs, axis=0)
            sims = mat @ probe
            max_sim = float(np.max(sims))
            centroid_sim = float(np.dot(entry["centroid"], probe))
            score = 0.6 * max_sim + 0.4 * centroid_sim
            if score > best_sim:
                best_sim = score
                best_student = entry

        matched = best_student is not None and best_sim >= threshold
        return {
            "matched": matched,
            "best_similarity": round(max(0.0, float(best_sim)), 4),
            "threshold": threshold,
            "student": best_student if matched else None,
        }


face_engine = FaceRecognitionEngine()
