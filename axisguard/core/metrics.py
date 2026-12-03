"""Posture geometry calculations, moving-average smoothing, and threshold evaluation."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import math
import time
from typing import Callable, Optional

from axisguard.config import BaselineConfig, ThresholdConfig
from axisguard.security import clamp_int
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


@dataclass(frozen=True)
class PostureEvaluation:
    """Evaluated posture snapshot after smoothing and baseline comparison."""

    roll_deg: float
    roll_delta_deg: float
    nose_shoulder_ratio: Optional[float]
    face_scale: float
    slouch_score: float
    shoulder_tilt_ratio: Optional[float]
    shoulder_delta: float
    is_bad_posture: bool
    primary_issue: str
    active_issues: tuple[str, ...]
    shoulder_sustained: bool = False
    shoulder_dampened: bool = False
    writing_mode: bool = False


class MovingAverageFilter:
    """Fixed-window moving average filter rejecting non-finite samples."""

    def __init__(self, window_size: int = 5) -> None:
        self._window_size = clamp_int(window_size, 5, 1, 30)
        self._buffer: deque[float] = deque(maxlen=self._window_size)

    @property
    def window_size(self) -> int:
        return self._window_size

    def update(self, value: Optional[float]) -> Optional[float]:
        if value is None or not math.isfinite(value):
            return self.current
        self._buffer.append(float(value))
        return self.current

    @property
    def current(self) -> Optional[float]:
        if not self._buffer:
            return None
        return float(sum(self._buffer) / len(self._buffer))

    def reset(self) -> None:
        self._buffer.clear()


class MetricSmoother:
    """Smooths posture angles and distances across recent frames to reduce landmark jitter."""

    def __init__(self, window_size: int = 5) -> None:
        self._window_size = clamp_int(window_size, 5, 1, 30)
        self.roll = MovingAverageFilter(self._window_size)
        self.nose_shoulder = MovingAverageFilter(self._window_size)
        self.face_scale = MovingAverageFilter(self._window_size)
        self.shoulder_tilt = MovingAverageFilter(self._window_size)

    def reset(self) -> None:
        self.roll.reset()
        self.nose_shoulder.reset()
        self.face_scale.reset()
        self.shoulder_tilt.reset()

    def set_window_size(self, window_size: int) -> None:
        size = clamp_int(window_size, 5, 1, 30)
        if size != self._window_size:
            self._window_size = size
            self.roll = MovingAverageFilter(size)
            self.nose_shoulder = MovingAverageFilter(size)
            self.face_scale = MovingAverageFilter(size)
            self.shoulder_tilt = MovingAverageFilter(size)


class ShoulderStabilityTracker:
    """Requires continuous, non-oscillating shoulder asymmetry across a rolling time window.

    Prevents transient arm raises, handwriting strokes, and mouse movements from triggering
    false-positive uneven shoulder alerts.
    """

    def __init__(
        self,
        clock: Callable[[], float] | None = None,
        min_samples: int = 6,
        max_step_jitter: float = 0.015,
    ) -> None:
        self._clock = clock or time.monotonic
        self._min_samples = max(3, int(min_samples))
        self._max_step_jitter = max(0.004, float(max_step_jitter))
        self._samples: deque[tuple[float, float]] = deque(maxlen=180)

    def reset(self) -> None:
        self._samples.clear()

    def observe(
        self,
        signed_shoulder_delta: Optional[float],
        threshold: float,
        hold_window_sec: float = 2.5,
        motion_dampening: bool = True,
    ) -> tuple[bool, bool]:
        """Record a sample and return ``(is_sustained, is_dampened_by_motion)``."""
        now = self._clock()
        window_sec = max(1.0, float(hold_window_sec))
        cutoff = now - window_sec

        while self._samples and self._samples[0][0] < cutoff:
            self._samples.popleft()

        if signed_shoulder_delta is None or not math.isfinite(signed_shoulder_delta):
            self._samples.clear()
            return False, False

        self._samples.append((now, float(signed_shoulder_delta)))
        if len(self._samples) < self._min_samples:
            return False, False

        span = self._samples[-1][0] - self._samples[0][0]
        if span < (window_sec * 0.75):
            return False, False

        vals = [v for _, v in self._samples]
        # Require all samples in the window to exceed threshold on the same side
        signs_pos = all(v > threshold for v in vals)
        signs_neg = all(v < -threshold for v in vals)
        if not (signs_pos or signs_neg):
            return False, False

        if motion_dampening and len(vals) >= 4:
            step_deltas = [abs(vals[i] - vals[i - 1]) for i in range(1, len(vals))]
            mean_step = sum(step_deltas) / len(step_deltas)
            spread = max(vals) - min(vals)
            if mean_step > self._max_step_jitter or spread > max(0.08, threshold * 0.75):
                return False, True

        return True, False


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

    imbalance = (p_left.y - p_right.y) / shoulder_width
    if not landmarks.mirrored:
        imbalance = -imbalance
    if not math.isfinite(imbalance):
        return None
    return float(imbalance)


def evaluate_posture(
    landmarks: PostureLandmarks,
    baseline: BaselineConfig,
    thresholds: ThresholdConfig,
    smoother: Optional[MetricSmoother] = None,
    shoulder_tracker: Optional[ShoulderStabilityTracker] = None,
) -> PostureEvaluation:
    """Evaluate smoothed posture geometry against personal baseline and user thresholds."""
    raw_roll = compute_head_roll_deg(landmarks)
    raw_ns = compute_nose_shoulder_ratio(landmarks)
    raw_scale = compute_face_scale(landmarks)
    raw_shoulder = compute_shoulder_imbalance(landmarks)

    if smoother is not None:
        roll_deg = smoother.roll.update(raw_roll)
        roll_deg = raw_roll if roll_deg is None else roll_deg
        ns_ratio = smoother.nose_shoulder.update(raw_ns) if raw_ns is not None else None
        face_scale = smoother.face_scale.update(raw_scale)
        face_scale = raw_scale if face_scale is None else face_scale
        shoulder_tilt = smoother.shoulder_tilt.update(raw_shoulder) if raw_shoulder is not None else None
    else:
        roll_deg = raw_roll
        ns_ratio = raw_ns
        face_scale = raw_scale
        shoulder_tilt = raw_shoulder

    roll_delta = roll_deg - baseline.head_roll_deg
    slouch = compute_slouch_metrics(
        landmarks,
        baseline,
        nose_shoulder_override=ns_ratio,
        face_scale_override=face_scale,
    )
    signed_shoulder_delta = (
        (shoulder_tilt - baseline.shoulder_tilt_ratio) if shoulder_tilt is not None else None
    )
    shoulder_delta = abs(signed_shoulder_delta) if signed_shoulder_delta is not None else 0.0

    writing_mode = bool(thresholds.writing_mode)
    effective_slouch_limit = thresholds.slouch_sensitivity + (
        thresholds.writing_mode_slouch_relax if writing_mode else 0.0
    )

    issues: list[tuple[float, str]] = []
    if abs(roll_delta) > thresholds.head_tilt_deg:
        label = "Head Tilted Left" if roll_delta < 0 else "Head Tilted Right"
        issues.append((abs(roll_delta) / max(thresholds.head_tilt_deg, 1.0), label))

    if slouch.slouch_score > effective_slouch_limit:
        issues.append(
            (slouch.slouch_score / max(effective_slouch_limit, 0.01), slouch.cause or "Straighten Neck")
        )

    shoulder_sustained = False
    shoulder_dampened = False
    if writing_mode:
        if shoulder_tracker is not None:
            shoulder_tracker.reset()
        if shoulder_delta > thresholds.shoulder_imbalance_threshold:
            shoulder_dampened = True
    else:
        if shoulder_tracker is not None:
            shoulder_sustained, shoulder_dampened = shoulder_tracker.observe(
                signed_shoulder_delta,
                thresholds.shoulder_imbalance_threshold,
                hold_window_sec=thresholds.shoulder_hold_window_sec,
                motion_dampening=thresholds.shoulder_motion_dampening,
            )
        else:
            shoulder_sustained = shoulder_delta > thresholds.shoulder_imbalance_threshold

        if shoulder_sustained and shoulder_delta > thresholds.shoulder_imbalance_threshold:
            issues.append(
                (
                    shoulder_delta / max(thresholds.shoulder_imbalance_threshold, 0.01),
                    "Shoulder Imbalance (Sustained)",
                )
            )

    issues.sort(key=lambda item: item[0], reverse=True)
    active_issues = tuple(label for _, label in issues)
    primary_issue = active_issues[0] if active_issues else ""

    return PostureEvaluation(
        roll_deg=float(roll_deg),
        roll_delta_deg=float(roll_delta),
        nose_shoulder_ratio=ns_ratio,
        face_scale=float(face_scale),
        slouch_score=float(slouch.slouch_score),
        shoulder_tilt_ratio=shoulder_tilt,
        shoulder_delta=float(shoulder_delta),
        is_bad_posture=bool(active_issues),
        primary_issue=primary_issue,
        active_issues=active_issues,
        shoulder_sustained=shoulder_sustained,
        shoulder_dampened=shoulder_dampened,
        writing_mode=writing_mode,
    )
