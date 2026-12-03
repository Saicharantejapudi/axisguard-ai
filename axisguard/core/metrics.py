"""Posture geometry calculations for lateral head tilt, forward slouch, and shoulder balance."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Optional

from axisguard.config import BaselineConfig
from axisguard.vision.landmarker import Point2D, PostureLandmarks

_MIN_EYE_SPAN = 1e-4
_MIN_SHOULDER_WIDTH = 0.05
_MIN_VISIBILITY = 0.45


@dataclass(frozen=True)
class SlouchMetrics:
    """Forward head and neck slouch measurements relative to calibrated baseline."""

    nose_shoulder_ratio: Optional[float]
    face_scale: float
    neck_drop_ratio: float
    lean_forward_ratio: float
    slouch_score: float
    cause: str


def compute_head_roll_deg(landmarks: PostureLandmarks) -> float:
    """Calculate signed lateral head roll angle in degrees relative to horizontal.

    Convention (anatomical user perspective):
    - Negative angle (< 0): user's head tilted toward their LEFT shoulder.
    - Positive angle (> 0): user's head tilted toward their RIGHT shoulder.
    """
    p_left: Point2D = landmarks.left_eye
    p_right: Point2D = landmarks.right_eye

    # Enforce screen left -> right orientation so atan2 stays within [-90, 90]
    if p_left.x > p_right.x:
        p_left, p_right = p_right, p_left

    dx = p_right.x - p_left.x
    dy = p_right.y - p_left.y

    if math.hypot(dx, dy) < _MIN_EYE_SPAN and landmarks.left_ear and landmarks.right_ear:
        e_left, e_right = landmarks.left_ear, landmarks.right_ear
        if e_left.x > e_right.x:
            e_left, e_right = e_right, e_left
        dx = e_right.x - e_left.x
        dy = e_right.y - e_left.y

    if math.hypot(dx, dy) < _MIN_EYE_SPAN:
        return 0.0

    angle_deg = math.degrees(math.atan2(dy, dx))
    if not landmarks.mirrored:
        angle_deg = -angle_deg

    if not math.isfinite(angle_deg):
        return 0.0
    return float(angle_deg)


def compute_face_scale(landmarks: PostureLandmarks) -> float:
    """Compute a normalized face scale proxy combining face height and interocular span."""
    raw = max(landmarks.face_height, landmarks.interocular_dist * 2.2)
    if not math.isfinite(raw):
        return 0.20
    return max(0.03, min(0.95, float(raw)))


def compute_nose_shoulder_ratio(landmarks: PostureLandmarks) -> Optional[float]:
    """Compute scale-invariant vertical nose-to-shoulder distance normalized by shoulder width."""
    ls = landmarks.left_shoulder
    rs = landmarks.right_shoulder
    if ls is None or rs is None:
        return None
    if ls.visibility < _MIN_VISIBILITY or rs.visibility < _MIN_VISIBILITY:
        return None

    shoulder_width = abs(rs.x - ls.x)
    if shoulder_width < _MIN_SHOULDER_WIDTH:
        return None

    shoulder_mid_y = 0.5 * (ls.y + rs.y)
    ratio = (shoulder_mid_y - landmarks.nose.y) / shoulder_width
    if not math.isfinite(ratio):
        return None
    return float(ratio)


def compute_slouch_metrics(
    landmarks: PostureLandmarks,
    baseline: BaselineConfig,
    nose_shoulder_override: Optional[float] = None,
    face_scale_override: Optional[float] = None,
) -> SlouchMetrics:
    """Compare current neck drop and screen proximity against calibrated baseline."""
    ns_ratio = (
        nose_shoulder_override
        if nose_shoulder_override is not None
        else compute_nose_shoulder_ratio(landmarks)
    )
    face_scale = face_scale_override if face_scale_override is not None else compute_face_scale(landmarks)

    neck_drop_ratio = 0.0
    if ns_ratio is not None and baseline.nose_shoulder_ratio > 0.05:
        neck_drop_ratio = max(
            0.0,
            (baseline.nose_shoulder_ratio - ns_ratio) / baseline.nose_shoulder_ratio,
        )

    lean_forward_ratio = 0.0
    if baseline.face_scale > 0.03:
        lean_forward_ratio = max(
            0.0,
            (face_scale - baseline.face_scale) / baseline.face_scale,
        )

    slouch_score = max(neck_drop_ratio, lean_forward_ratio)
    if slouch_score <= 0.0:
        cause = ""
    elif lean_forward_ratio > neck_drop_ratio:
        cause = "Leaning Forward"
    else:
        cause = "Straighten Neck"

    return SlouchMetrics(
        nose_shoulder_ratio=ns_ratio,
        face_scale=face_scale,
        neck_drop_ratio=float(neck_drop_ratio),
        lean_forward_ratio=float(lean_forward_ratio),
        slouch_score=float(slouch_score),
        cause=cause,
    )


def compute_shoulder_imbalance(landmarks: PostureLandmarks) -> Optional[float]:
    """Compute signed vertical shoulder asymmetry normalized by shoulder width.

    Returns ``None`` if shoulder landmarks are missing or low-confidence.
    """
    ls = landmarks.left_shoulder
    rs = landmarks.right_shoulder
    if ls is None or rs is None:
        return None
    if ls.visibility < _MIN_VISIBILITY or rs.visibility < _MIN_VISIBILITY:
        return None

    p_left, p_right = (ls, rs) if ls.x <= rs.x else (rs, ls)
    shoulder_width = p_right.x - p_left.x
    if shoulder_width < _MIN_SHOULDER_WIDTH:
        return None

    # Positive when user's left shoulder drops lower than right shoulder (screen y increases downward)
    imbalance = (p_left.y - p_right.y) / shoulder_width
    if not landmarks.mirrored:
        imbalance = -imbalance
    if not math.isfinite(imbalance):
        return None
    return float(imbalance)
