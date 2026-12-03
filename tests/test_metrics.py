"""Unit tests for lateral head tilt, slouch thresholds, shoulder imbalance, and smoothing."""

from __future__ import annotations

import math

import pytest

from axisguard.config import BaselineConfig, ThresholdConfig
from axisguard.core.metrics import (
    MetricSmoother,
    MovingAverageFilter,
    ShoulderStabilityTracker,
    compute_head_roll_deg,
    compute_nose_shoulder_ratio,
    compute_shoulder_imbalance,
    compute_slouch_metrics,
    evaluate_posture,
)
from axisguard.vision.landmarker import Point2D, PostureLandmarks


def make_landmarks(
    *,
    left_eye: tuple[float, float] = (0.45, 0.30),
    right_eye: tuple[float, float] = (0.55, 0.30),
    nose: tuple[float, float] = (0.50, 0.36),
    left_shoulder: tuple[float, float, float] | None = (0.30, 0.60, 0.95),
    right_shoulder: tuple[float, float, float] | None = (0.70, 0.60, 0.95),
    face_height: float = 0.22,
    mirrored: bool = True,
) -> PostureLandmarks:
    le = Point2D(*left_eye, 1.0)
    re = Point2D(*right_eye, 1.0)
    interocular = math.hypot(re.x - le.x, re.y - le.y)
    ls = Point2D(*left_shoulder) if left_shoulder is not None else None
    rs = Point2D(*right_shoulder) if right_shoulder is not None else None
    return PostureLandmarks(
        nose=Point2D(*nose, 1.0),
        left_eye=le,
        right_eye=re,
        left_ear=Point2D(0.40, 0.32, 0.9),
        right_ear=Point2D(0.60, 0.32, 0.9),
        left_shoulder=ls,
        right_shoulder=rs,
        face_width=0.18,
        face_height=face_height,
        interocular_dist=interocular,
        mirrored=mirrored,
    )


def test_neutral_head_roll_is_zero() -> None:
    lm = make_landmarks()
    assert compute_head_roll_deg(lm) == pytest.approx(0.0, abs=1e-6)


def test_left_and_right_head_tilt_angles() -> None:
    # Mirrored preview: tilting head toward user's left drops left eye (larger y)
    tilted_left = make_landmarks(left_eye=(0.45, 0.33), right_eye=(0.55, 0.30))
    # atan2(0.30 - 0.33, 0.10) = atan2(-0.03, 0.10) ~= -16.699 deg
    assert compute_head_roll_deg(tilted_left) == pytest.approx(-16.6992, abs=1e-2)

    tilted_right = make_landmarks(left_eye=(0.45, 0.30), right_eye=(0.55, 0.33))
    assert compute_head_roll_deg(tilted_right) == pytest.approx(16.6992, abs=1e-2)


def test_unmirrored_roll_preserves_anatomical_direction() -> None:
    # Unmirrored: user's left side sits at larger x; dropping user's left ear drops right-side eye
    tilted_left_unmirrored = make_landmarks(
        left_eye=(0.45, 0.30), right_eye=(0.55, 0.33), mirrored=False
    )
    assert compute_head_roll_deg(tilted_left_unmirrored) < -15.0


def test_forward_neck_drop_and_lean_closer_detection() -> None:
    # Baseline: nose at y=0.36, shoulders at y=0.60 (span x=0.40) => ratio = 0.24 / 0.40 = 0.60
    baseline = BaselineConfig(
        calibrated=True,
        head_roll_deg=0.0,
        nose_shoulder_ratio=0.60,
        face_scale=0.22,
        shoulder_tilt_ratio=0.0,
    )
    # Head drops down toward shoulders: nose.y = 0.48 => ratio = 0.12 / 0.40 = 0.30 (50% drop)
    dropped = make_landmarks(nose=(0.50, 0.48))
    slouch_drop = compute_slouch_metrics(dropped, baseline)
    assert slouch_drop.nose_shoulder_ratio == pytest.approx(0.30, abs=1e-6)
    assert slouch_drop.neck_drop_ratio == pytest.approx(0.50, abs=1e-6)
    assert slouch_drop.cause == "Straighten Neck"

    # Leaning closer to screen: face height grows from 0.22 to 0.33 (+50%)
    closer = make_landmarks(face_height=0.33)
    slouch_close = compute_slouch_metrics(closer, baseline)
    assert slouch_close.lean_forward_ratio == pytest.approx(0.50, abs=1e-6)
    assert slouch_close.cause == "Leaning Forward"


def test_shoulder_imbalance_and_visibility_guard() -> None:
    uneven = make_landmarks(
        left_shoulder=(0.30, 0.66, 0.95),
        right_shoulder=(0.70, 0.58, 0.95),
    )
    ratio = compute_shoulder_imbalance(uneven)
    assert ratio is not None
    assert ratio == pytest.approx((0.66 - 0.58) / 0.40, abs=1e-6)

    low_vis = make_landmarks(
        left_shoulder=(0.30, 0.66, 0.10),
        right_shoulder=(0.70, 0.58, 0.95),
    )
    assert compute_shoulder_imbalance(low_vis) is None
    assert compute_nose_shoulder_ratio(low_vis) is None


def test_moving_average_filter_reduces_jitter_and_ignores_nan() -> None:
    flt = MovingAverageFilter(window_size=4)
    vals = [10.0, 14.0, float("nan"), 12.0, 12.0]
    out = None
    for v in vals:
        out = flt.update(v)
    assert out == pytest.approx(12.0, abs=1e-6)


def test_evaluate_posture_adapts_to_personal_baseline() -> None:
    # User naturally has slight +4 deg tilt in baseline; +11 deg absolute is only +7 deg delta (< 12)
    baseline = BaselineConfig(
        calibrated=True,
        head_roll_deg=4.0,
        nose_shoulder_ratio=0.60,
        face_scale=0.22,
        shoulder_tilt_ratio=0.0,
    )
    thresholds = ThresholdConfig(head_tilt_deg=12.0, slouch_sensitivity=0.15, shoulder_imbalance_threshold=0.08)
    smoother = MetricSmoother(window_size=1)

    mild = make_landmarks(left_eye=(0.45, 0.30), right_eye=(0.55, 0.319))  # ~10.76 deg (< 4+12=16)
    ev_good = evaluate_posture(mild, baseline, thresholds, smoother=smoother)
    assert not ev_good.is_bad_posture
    assert ev_good.primary_issue == ""

    severe_left = make_landmarks(left_eye=(0.45, 0.335), right_eye=(0.55, 0.30))  # ~-19.3 deg
    ev_bad = evaluate_posture(severe_left, baseline, thresholds, smoother=smoother)
    assert ev_bad.is_bad_posture
    assert ev_bad.primary_issue == "Head Tilted Left"


def test_shoulder_stability_ignores_transient_and_oscillating_motion() -> None:
    now = [10.0]
    tracker = ShoulderStabilityTracker(clock=lambda: now[0], min_samples=5, max_step_jitter=0.015)

    # Brief 1.0s spike (< 2.5s window) should NOT be sustained
    for _ in range(5):
        sustained, dampened = tracker.observe(0.18, threshold=0.14, hold_window_sec=2.5, motion_dampening=True)
        now[0] += 0.2
        assert not sustained
        assert not dampened

    # Oscillating handwriting/mouse arm jitter above threshold must be dampened
    tracker.reset()
    oscillating = [0.16, 0.20, 0.15, 0.21, 0.16, 0.22, 0.15, 0.21]
    last_sustained, last_dampened = False, False
    for val in oscillating:
        last_sustained, last_dampened = tracker.observe(
            val, threshold=0.14, hold_window_sec=2.0, motion_dampening=True
        )
        now[0] += 0.3
    assert last_sustained is False
    assert last_dampened is True

    # Steady continuous asymmetry held >2.0s triggers sustained alert
    tracker.reset()
    for _ in range(8):
        last_sustained, last_dampened = tracker.observe(
            0.19, threshold=0.14, hold_window_sec=2.0, motion_dampening=True
        )
        now[0] += 0.3
    assert last_sustained is True
    assert last_dampened is False


def test_writing_mode_suppresses_shoulders_while_preserving_head_tilt_and_slouch() -> None:
    baseline = BaselineConfig(
        calibrated=True,
        head_roll_deg=0.0,
        nose_shoulder_ratio=0.60,
        face_scale=0.22,
        shoulder_tilt_ratio=0.0,
    )
    thresholds = ThresholdConfig(
        head_tilt_deg=12.0,
        slouch_sensitivity=0.15,
        shoulder_imbalance_threshold=0.14,
        writing_mode=True,
        writing_mode_slouch_relax=0.06,
    )
    smoother = MetricSmoother(window_size=1)

    # Uneven shoulders while writing/mousing must be dampened in Writing Mode
    uneven_writing = make_landmarks(
        left_shoulder=(0.30, 0.69, 0.95),
        right_shoulder=(0.70, 0.58, 0.95),  # delta = 0.11 / 0.40 = 0.275 > 0.14
    )
    ev = evaluate_posture(uneven_writing, baseline, thresholds, smoother=smoother)
    assert ev.writing_mode is True
    assert ev.shoulder_dampened is True
    assert ev.shoulder_sustained is False
    assert not ev.is_bad_posture

    # Slight downward look at notes (~18% slouch <= 15% + 6% = 21%) stays comfortable
    mild_look_down = make_landmarks(nose=(0.50, 0.405))  # (0.60-0.405)/0.40 = 0.4875 -> ~18.75% drop
    ev_mild = evaluate_posture(mild_look_down, baseline, thresholds, smoother=smoother)
    assert not ev_mild.is_bad_posture

    # Head tilt still triggers immediately in Writing Mode
    tilted_writing = make_landmarks(
        left_eye=(0.45, 0.335),
        right_eye=(0.55, 0.30),
        left_shoulder=(0.30, 0.69, 0.95),
        right_shoulder=(0.70, 0.58, 0.95),
    )
    ev_tilt = evaluate_posture(tilted_writing, baseline, thresholds, smoother=smoother)
    assert ev_tilt.is_bad_posture
    assert ev_tilt.primary_issue == "Head Tilted Left"
