"""Posture landmark vector overlays and RGB preview frame conversion."""

from __future__ import annotations

from typing import Optional

import cv2
import numpy as np
from PIL import Image

from axisguard.config import BaselineConfig
from axisguard.core.metrics import PostureEvaluation
from axisguard.vision.landmarker import PostureLandmarks


def _to_px(x: float, y: float, width: int, height: int) -> tuple[int, int]:
    px = int(max(0, min(width - 1, round(x * width))))
    py = int(max(0, min(height - 1, round(y * height))))
    return px, py


def draw_posture_overlay(
    frame_bgr: np.ndarray,
    landmarks: Optional[PostureLandmarks],
    evaluation: Optional[PostureEvaluation],
    baseline: Optional[BaselineConfig] = None,
) -> np.ndarray:
    """Draw crisp posture alignment lines and angle readouts onto a copy of ``frame_bgr``."""
    canvas = frame_bgr.copy()
    h, w = canvas.shape[:2]

    if landmarks is None:
        cv2.putText(
            canvas,
            "No face detected - adjust lighting or camera angle",
            (18, 34),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (180, 190, 210),
            1,
            cv2.LINE_AA,
        )
        return canvas

    is_bad = bool(evaluation and evaluation.is_bad_posture)
    primary_color = (68, 68, 239) if is_bad else (129, 185, 16)  # BGR: coral red or emerald
    guide_color = (212, 182, 6)  # BGR: cyan

    le = _to_px(landmarks.left_eye.x, landmarks.left_eye.y, w, h)
    re = _to_px(landmarks.right_eye.x, landmarks.right_eye.y, w, h)
    nose = _to_px(landmarks.nose.x, landmarks.nose.y, w, h)

    # Neutral horizontal reference line through eye midpoint
    mid_ex = (le[0] + re[0]) // 2
    mid_ey = (le[1] + re[1]) // 2
    cv2.line(canvas, (mid_ex - 65, mid_ey), (mid_ex + 65, mid_ey), (100, 116, 139), 1, cv2.LINE_AA)

    # Eye-axis line + eye dots + nose dot
    cv2.line(canvas, le, re, primary_color, 2, cv2.LINE_AA)
    cv2.circle(canvas, le, 4, guide_color, -1, cv2.LINE_AA)
    cv2.circle(canvas, re, 4, guide_color, -1, cv2.LINE_AA)
    cv2.circle(canvas, nose, 5, primary_color, -1, cv2.LINE_AA)

    # Shoulder-axis line and neck plumb line when shoulders are visible
    ls_lm = landmarks.left_shoulder
    rs_lm = landmarks.right_shoulder
    if ls_lm is not None and rs_lm is not None and ls_lm.visibility >= 0.45 and rs_lm.visibility >= 0.45:
        ls = _to_px(ls_lm.x, ls_lm.y, w, h)
        rs = _to_px(rs_lm.x, rs_lm.y, w, h)
        s_mid = ((ls[0] + rs[0]) // 2, (ls[1] + rs[1]) // 2)
        cv2.line(canvas, ls, rs, guide_color, 2, cv2.LINE_AA)
        cv2.line(canvas, nose, s_mid, primary_color, 2, cv2.LINE_AA)
        cv2.circle(canvas, ls, 5, guide_color, -1, cv2.LINE_AA)
        cv2.circle(canvas, rs, 5, guide_color, -1, cv2.LINE_AA)

    # Translucent HUD badge in top-left corner
    if evaluation is not None:
        hud = f"Roll {evaluation.roll_delta_deg:+.1f} deg | Slouch {int(round(evaluation.slouch_score * 100))}%"
        if evaluation.writing_mode:
            hud += " | Writing Mode"
        if baseline and not baseline.calibrated:
            hud += " | Uncalibrated"
        cv2.rectangle(canvas, (10, 10), (10 + len(hud) * 8 + 16, 38), (15, 20, 30), -1)
        cv2.putText(
            canvas,
            hud,
            (18, 29),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.50,
            (241, 245, 249),
            1,
            cv2.LINE_AA,
        )

    return canvas


def bgr_to_pil_image(frame_bgr: np.ndarray) -> Image.Image:
    """Convert an in-memory BGR OpenCV image to a PIL RGB Image."""
    rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
    return Image.fromarray(rgb)
