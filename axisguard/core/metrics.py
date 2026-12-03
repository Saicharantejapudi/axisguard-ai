"""Posture geometry calculations for lateral head tilt, forward slouch, and shoulder balance."""

from __future__ import annotations

import math

from axisguard.vision.landmarker import Point2D, PostureLandmarks

_MIN_EYE_SPAN = 1e-4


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
