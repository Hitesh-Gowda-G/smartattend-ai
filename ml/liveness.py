"""Dedicated Liveness & Anti-Spoofing Security Component.

IMPORTANT SECURITY NOTE:
Ordinary facial embedding similarity matching (e.g., InsightFace cosine similarity)
cannot distinguish a live 3D human face from a high-resolution photograph, printed
picture, or phone/tablet screen replay. This module implements a separate multi-signal
liveness pipeline combining:
1. Texture & 2D FFT frequency analysis (moire/grid and print-smoothness detection).
2. Color-space & specular screen glare / replay reflection analysis.
3. Temporal multi-frame micro-motion & eye-region dynamic consistency.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Deque, Optional

import cv2
import numpy as np

from config.settings import Config


@dataclass
class LivenessResult:
    is_live: bool
    liveness_score: float
    texture_score: float
    reflection_score: float
    temporal_score: float
    temporal_verified: bool
    status: str  # LIVE | SPOOF_SUSPECTED | PENDING_MOTION
    reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "is_live": self.is_live,
            "liveness_score": round(self.liveness_score, 4),
            "texture_score": round(self.texture_score, 4),
            "reflection_score": round(self.reflection_score, 4),
            "temporal_score": round(self.temporal_score, 4),
            "temporal_verified": self.temporal_verified,
            "status": self.status,
            "reasons": self.reasons,
        }


class LivenessDetector:
    """Multi-signal anti-spoofing detector kept separate from identity matching."""

    def __init__(self, min_score: Optional[float] = None, buffer_ttl_sec: float = 12.0) -> None:
        self.min_score = min_score if min_score is not None else Config.LIVENESS_MIN_SCORE
        self.buffer_ttl_sec = buffer_ttl_sec
        self._lock = threading.Lock()
        # Maps stream_key -> deque of (timestamp, resized_gray_128x128, kps)
        self._history: dict[str, Deque[tuple[float, np.ndarray, Optional[np.ndarray]]]] = {}

    def _prune_expired(self, now: float) -> None:
        expired = [
            key
            for key, dq in self._history.items()
            if not dq or (now - dq[-1][0]) > self.buffer_ttl_sec
        ]
        for key in expired:
            del self._history[key]

    @staticmethod
    def _extract_roi(image_bgr: np.ndarray, bbox: tuple[int, int, int, int]) -> np.ndarray:
        h, w = image_bgr.shape[:2]
        x1, y1, x2, y2 = [int(v) for v in bbox]
        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(w, x2), min(h, y2)
        return image_bgr[y1:y2, x1:x2]

    @staticmethod
    def _score_texture_frequency(roi_bgr: np.ndarray) -> tuple[float, list[str]]:
        """Detect printed-photo smoothness and screen pixel-grid / moire artifacts."""
        reasons: list[str] = []
        gray = cv2.cvtColor(roi_bgr, cv2.COLOR_BGR2GRAY)
        resized = cv2.resize(gray, (128, 128), interpolation=cv2.INTER_AREA)

        # 1. Local micro-texture energy via Laplacian + Sobel gradients
        lap_var = float(cv2.Laplacian(resized, cv2.CV_64F).var())
        gx = cv2.Sobel(resized, cv2.CV_64F, 1, 0, ksize=3)
        gy = cv2.Sobel(resized, cv2.CV_64F, 0, 1, ksize=3)
        grad_mag = np.sqrt(gx * gx + gy * gy)
        high_grad_ratio = float(np.mean(grad_mag > 18.0))

        # 2. 2D FFT frequency band analysis: screens often exhibit sharp high-freq periodic peaks
        f = np.fft.fft2(resized.astype(np.float32))
        fshift = np.fft.fftshift(f)
        mag = np.log1p(np.abs(fshift))
        cy, cx = 64, 64
        yy, xx = np.ogrid[:128, :128]
        dist = np.sqrt((yy - cy) ** 2 + (xx - cx) ** 2)

        mid_band = mag[(dist >= 8) & (dist <= 32)]
        high_band = mag[(dist > 32) & (dist <= 60)]
        mid_energy = float(np.mean(mid_band)) if mid_band.size else 1.0
        high_energy = float(np.mean(high_band)) if high_band.size else 0.0
        # Check periodic spikes in high band (moire grid peaks)
        high_peak_ratio = float(np.max(high_band) / max(1e-5, np.mean(high_band))) if high_band.size else 1.0
        freq_ratio = high_energy / max(1e-5, mid_energy)

        score = 0.72
        if lap_var < 28.0:
            score -= 0.30
            reasons.append("Flat/low micro-texture consistent with printed or blurred replay.")
        elif lap_var > 65.0:
            score += 0.12

        if high_grad_ratio < 0.12:
            score -= 0.15
        elif high_grad_ratio > 0.25:
            score += 0.08

        if high_peak_ratio > 2.35 and freq_ratio > 0.86:
            score -= 0.35
            reasons.append("Periodic high-frequency pattern (possible screen moire artifact).")

        return float(np.clip(score, 0.0, 1.0)), reasons

    @staticmethod
    def _score_color_and_reflection(
        image_bgr: np.ndarray, roi_bgr: np.ndarray, bbox: tuple[int, int, int, int]
    ) -> tuple[float, list[str]]:
        """Detect backlit screen glare, unnatural blue cast, and rectangular bezel borders."""
        reasons: list[str] = []
        hsv = cv2.cvtColor(roi_bgr, cv2.COLOR_BGR2HSV)
        ycrcb = cv2.cvtColor(roi_bgr, cv2.COLOR_BGR2YCrCb)

        v_channel = hsv[:, :, 2]
        s_channel = hsv[:, :, 1]
        # Specular glare: very bright low-saturation patches typical of glass phone/tablet displays
        glare_mask = (v_channel > 245) & (s_channel < 28)
        glare_ratio = float(np.mean(glare_mask))

        # Backlit screen blue cast check inside face ROI
        b_mean, g_mean, r_mean = [float(np.mean(roi_bgr[:, :, i])) for i in range(3)]
        blue_dominance = (b_mean - r_mean) / max(1.0, g_mean)

        # Skin chrominance naturalness variance (Cr/Cb spread)
        cr_std = float(np.std(ycrcb[:, :, 1]))
        cb_std = float(np.std(ycrcb[:, :, 2]))
        chroma_spread = cr_std + cb_std

        # Check expanded area around face for sharp rectangular screen borders
        h, w = image_bgr.shape[:2]
        x1, y1, x2, y2 = [int(v) for v in bbox]
        pad_x = max(15, int(0.35 * (x2 - x1)))
        pad_y = max(15, int(0.35 * (y2 - y1)))
        ex1, ey1 = max(0, x1 - pad_x), max(0, y1 - pad_y)
        ex2, ey2 = min(w, x2 + pad_x), min(h, y2 + pad_y)
        surround = image_bgr[ey1:ey2, ex1:ex2]
        rectangular_bezel = False
        if surround.size > 0:
            s_gray = cv2.cvtColor(surround, cv2.COLOR_BGR2GRAY)
            edges = cv2.Canny(s_gray, 70, 180)
            lines = cv2.HoughLinesP(
                edges, 1, np.pi / 180, threshold=60,
                minLineLength=max(40, int(0.55 * (x2 - x1))), maxLineGap=10
            )
            if lines is not None and len(lines) >= 4:
                seg = np.asarray(lines).reshape(-1, 4)
                horiz = sum(1 for ln in seg if abs(int(ln[1]) - int(ln[3])) < 5)
                vert = sum(1 for ln in seg if abs(int(ln[0]) - int(ln[2])) < 5)
                if horiz >= 2 and vert >= 2:
                    rectangular_bezel = True

        score = 0.78
        if glare_ratio > 0.08:
            score -= 0.35
            reasons.append("Specular display glare detected across face region.")
        if blue_dominance > 0.25:
            score -= 0.25
            reasons.append("Strong backlit blue color cast detected.")
        if chroma_spread < 10.0:
            score -= 0.20
            reasons.append("Compressed skin chrominance range (flat replay surface).")
        if rectangular_bezel:
            score -= 0.30
            reasons.append("Rectangular device/photo frame edges detected around face.")

        return float(np.clip(score, 0.0, 1.0)), reasons

    def _score_temporal_dynamics(
        self,
        stream_key: Optional[str],
        roi_bgr: np.ndarray,
        kps: Optional[np.ndarray],
        bbox: tuple[int, int, int, int],
    ) -> tuple[float, bool, list[str]]:
        """Verify natural micro-motion and non-frozen facial dynamics across recent frames."""
        if not stream_key:
            return 0.65, False, []

        now = time.monotonic()
        gray = cv2.cvtColor(roi_bgr, cv2.COLOR_BGR2GRAY)
        norm_face = cv2.resize(gray, (96, 96), interpolation=cv2.INTER_AREA)

        # Normalize keypoints relative to bbox so global hand-shake cancels out
        norm_kps: Optional[np.ndarray] = None
        if kps is not None and len(kps) >= 5:
            x1, y1, x2, y2 = bbox
            bw = max(1.0, float(x2 - x1))
            bh = max(1.0, float(y2 - y1))
            norm_kps = np.column_stack(
                [(kps[:, 0] - x1) / bw, (kps[:, 1] - y1) / bh]
            ).astype(np.float32)

        with self._lock:
            self._prune_expired(now)
            dq = self._history.setdefault(stream_key, deque(maxlen=8))
            dq.append((now, norm_face, norm_kps))
            samples = list(dq)

        if len(samples) < 2:
            return 0.60, False, []

        # Compare adjacent frames for micro-motion vs static frozen photo
        diffs = []
        kps_deltas = []
        for idx in range(1, len(samples)):
            prev_t, prev_img, prev_kps = samples[idx - 1]
            curr_t, curr_img, curr_kps = samples[idx]
            if (curr_t - prev_t) > 5.0:
                continue
            mad = float(np.mean(cv2.absdiff(prev_img, curr_img)))
            diffs.append(mad)
            if prev_kps is not None and curr_kps is not None:
                kps_deltas.append(float(np.mean(np.linalg.norm(curr_kps - prev_kps, axis=1))))

        if not diffs:
            return 0.60, False, []

        mean_diff = float(np.mean(diffs))
        reasons: list[str] = []
        score = 0.78

        # Perfectly frozen / static frame replay has virtually 0 pixel delta
        if mean_diff < 0.75:
            score = 0.18
            reasons.append("Static/frozen facial frames detected (no natural micro-motion).")
        elif mean_diff > 48.0:
            score = 0.35
            reasons.append("Abrupt frame jump / video replay splice detected.")
        elif 1.2 <= mean_diff <= 28.0:
            score = 0.85

        if kps_deltas:
            mean_kps_delta = float(np.mean(kps_deltas))
            if mean_kps_delta < 0.0012 and mean_diff < 1.5:
                score = min(score, 0.25)
                if "Static/frozen" not in " ".join(reasons):
                    reasons.append("Rigid landmark geometry across frames (possible held photo).")

        return float(np.clip(score, 0.0, 1.0)), True, reasons

    def check(
        self,
        image_bgr: np.ndarray,
        bbox: tuple[int, int, int, int],
        kps: Optional[np.ndarray] = None,
        stream_key: Optional[str] = None,
        require_temporal: bool = False,
    ) -> LivenessResult:
        """Run independent liveness evaluation on a detected face bounding box."""
        roi = self._extract_roi(image_bgr, bbox)
        if roi.size == 0 or min(roi.shape[:2]) < 32:
            return LivenessResult(
                is_live=False,
                liveness_score=0.0,
                texture_score=0.0,
                reflection_score=0.0,
                temporal_score=0.0,
                temporal_verified=False,
                status="SPOOF_SUSPECTED",
                reasons=["Face region too small for liveness verification."],
            )

        tex_score, tex_reasons = self._score_texture_frequency(roi)
        ref_score, ref_reasons = self._score_color_and_reflection(image_bgr, roi, bbox)
        tmp_score, tmp_verified, tmp_reasons = self._score_temporal_dynamics(
            stream_key, roi, kps, bbox
        )

        reasons = tex_reasons + ref_reasons + tmp_reasons
        if tmp_verified:
            combined = 0.35 * tex_score + 0.35 * ref_score + 0.30 * tmp_score
        else:
            combined = 0.50 * tex_score + 0.50 * ref_score

        if require_temporal and not tmp_verified:
            return LivenessResult(
                is_live=False,
                liveness_score=float(combined),
                texture_score=tex_score,
                reflection_score=ref_score,
                temporal_score=tmp_score,
                temporal_verified=False,
                status="PENDING_MOTION",
                reasons=reasons + ["Collecting consecutive frames for temporal liveness check."],
            )

        is_live = (combined >= self.min_score) and (tex_score >= 0.40) and (ref_score >= 0.40)
        if tmp_verified and tmp_score < 0.35:
            is_live = False

        status = "LIVE" if is_live else "SPOOF_SUSPECTED"
        return LivenessResult(
            is_live=is_live,
            liveness_score=float(combined),
            texture_score=tex_score,
            reflection_score=ref_score,
            temporal_score=tmp_score,
            temporal_verified=tmp_verified,
            status=status,
            reasons=reasons,
        )
