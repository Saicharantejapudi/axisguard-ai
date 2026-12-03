"""3-second countdown baseline calibration routine for personal posture adaptation."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import math
import statistics
import time
from typing import Callable, Optional

from axisguard.config import BaselineConfig, ConfigManager
from axisguard.core.metrics import (
    MetricSmoother,
    compute_face_scale,
    compute_head_roll_deg,
    compute_nose_shoulder_ratio,
    compute_shoulder_imbalance,
)
from axisguard.logger import get_logger
from axisguard.vision.landmarker import PostureLandmarks

_log = get_logger("core.calibration")


class CalibrationState(str, Enum):
    IDLE = "idle"
    COUNTDOWN = "countdown"
    COMPLETED = "completed"
    FAILED = "failed"


@dataclass(frozen=True)
class CalibrationProgress:
    state: CalibrationState
    remaining_sec: float
    progress_ratio: float
    sample_count: int
    message: str
    baseline: Optional[BaselineConfig] = None


class CalibrationManager:
    """Manages a 3-second countdown calibration and computes median baseline metrics."""

    def __init__(
        self,
        countdown_sec: float = 3.0,
        sample_window_sec: float = 1.0,
        min_samples: int = 3,
        clock: Callable[[], float] | None = None,
        config_manager: ConfigManager | None = None,
    ) -> None:
        self._countdown_sec = max(1.0, float(countdown_sec))
        self._sample_window_sec = min(self._countdown_sec, max(0.3, float(sample_window_sec)))
        self._min_samples = max(1, int(min_samples))
        self._clock = clock or time.monotonic
        self._config_manager = config_manager

        self._state = CalibrationState.IDLE
        self._started_at = 0.0
        self._last_error = ""
        self._roll_samples: list[float] = []
        self._ns_samples: list[float] = []
        self._scale_samples: list[float] = []
        self._shoulder_samples: list[float] = []
        self._result: Optional[BaselineConfig] = None

    @property
    def state(self) -> CalibrationState:
        return self._state

    @property
    def is_running(self) -> bool:
        return self._state == CalibrationState.COUNTDOWN

    def start(self, countdown_sec: Optional[float] = None) -> CalibrationProgress:
        """Begin a new calibration countdown."""
        if countdown_sec is not None:
            self._countdown_sec = max(1.0, float(countdown_sec))
            self._sample_window_sec = min(self._countdown_sec, self._sample_window_sec)

        self._started_at = self._clock()
        self._state = CalibrationState.COUNTDOWN
        self._last_error = ""
        self._roll_samples.clear()
        self._ns_samples.clear()
        self._scale_samples.clear()
        self._shoulder_samples.clear()
        self._result = None
        _log.info("Started %.1fs posture calibration countdown", self._countdown_sec)
        return self.status()

    def recalibrate(
        self,
        smoother: Optional[MetricSmoother] = None,
        countdown_sec: Optional[float] = None,
    ) -> CalibrationProgress:
        """Reset smoothing filters and start a fresh re-calibration countdown."""
        if smoother is not None:
            smoother.reset()
        self.cancel()
        _log.info("Initiating posture re-calibration for updated seating or screen angle")
        return self.start(countdown_sec=countdown_sec)

    def cancel(self) -> None:
        """Cancel an in-progress calibration cleanly."""
        self._state = CalibrationState.IDLE
        self._roll_samples.clear()
        self._ns_samples.clear()
        self._scale_samples.clear()
        self._shoulder_samples.clear()

    def status(self) -> CalibrationProgress:
        """Return current countdown progress snapshot."""
        if self._state != CalibrationState.COUNTDOWN:
            return CalibrationProgress(
                state=self._state,
                remaining_sec=0.0,
                progress_ratio=1.0 if self._state == CalibrationState.COMPLETED else 0.0,
                sample_count=len(self._roll_samples),
                message=self._last_error or ("Calibration complete" if self._state == CalibrationState.COMPLETED else "Ready"),
                baseline=self._result,
            )

        elapsed = max(0.0, self._clock() - self._started_at)
        remaining = max(0.0, self._countdown_sec - elapsed)
        ratio = min(1.0, elapsed / self._countdown_sec)
        return CalibrationProgress(
            state=self._state,
            remaining_sec=remaining,
            progress_ratio=ratio,
            sample_count=len(self._roll_samples),
            message=f"Sit upright and look straight... {max(1, math.ceil(remaining))}s",
            baseline=None,
        )

    def update(self, landmarks: Optional[PostureLandmarks]) -> CalibrationProgress:
        """Advance calibration state and collect samples during the settle window."""
        if self._state != CalibrationState.COUNTDOWN:
            return self.status()

        elapsed = max(0.0, self._clock() - self._started_at)
        in_sample_window = elapsed >= (self._countdown_sec - self._sample_window_sec)

        if in_sample_window and landmarks is not None:
            roll = compute_head_roll_deg(landmarks)
            scale = compute_face_scale(landmarks)
            ns_ratio = compute_nose_shoulder_ratio(landmarks)
            sh_ratio = compute_shoulder_imbalance(landmarks)

            if math.isfinite(roll) and math.isfinite(scale):
                self._roll_samples.append(roll)
                self._scale_samples.append(scale)
                if ns_ratio is not None and math.isfinite(ns_ratio):
                    self._ns_samples.append(ns_ratio)
                if sh_ratio is not None and math.isfinite(sh_ratio):
                    self._shoulder_samples.append(sh_ratio)

        if elapsed < self._countdown_sec:
            return self.status()

        if len(self._roll_samples) < self._min_samples:
            self._state = CalibrationState.FAILED
            self._last_error = (
                "Calibration failed: face not clearly visible. Check lighting and stay centered."
            )
            _log.warning("Calibration failed (samples=%d < %d)", len(self._roll_samples), self._min_samples)
            return CalibrationProgress(
                state=CalibrationState.FAILED,
                remaining_sec=0.0,
                progress_ratio=0.0,
                sample_count=len(self._roll_samples),
                message=self._last_error,
                baseline=None,
            )

        roll_med = statistics.median(self._roll_samples)
        ns_med = statistics.median(self._ns_samples) if self._ns_samples else 0.38
        scale_med = statistics.median(self._scale_samples)
        sh_med = statistics.median(self._shoulder_samples) if self._shoulder_samples else 0.0

        if self._config_manager is not None:
            baseline = self._config_manager.update_baseline(
                head_roll_deg=roll_med,
                nose_shoulder_ratio=ns_med,
                face_scale=scale_med,
                shoulder_tilt_ratio=sh_med,
            )
        else:
            baseline = BaselineConfig.from_dict(
                {
                    "calibrated": True,
                    "head_roll_deg": roll_med,
                    "nose_shoulder_ratio": ns_med,
                    "face_scale": scale_med,
                    "shoulder_tilt_ratio": sh_med,
                    "calibrated_at": "",
                }
            )
        self._result = baseline
        self._state = CalibrationState.COMPLETED
        _log.info(
            "Calibration succeeded (samples=%d, roll=%.2f, ns=%.3f, scale=%.3f)",
            len(self._roll_samples),
            baseline.head_roll_deg,
            baseline.nose_shoulder_ratio,
            baseline.face_scale,
        )
        return CalibrationProgress(
            state=CalibrationState.COMPLETED,
            remaining_sec=0.0,
            progress_ratio=1.0,
            sample_count=len(self._roll_samples),
            message="Baseline calibrated!",
            baseline=baseline,
        )


class SetupDriftDetector:
    """Detects sustained camera angle / seating height changes suggesting re-calibration."""

    def __init__(self, required_frames: int = 45, shift_threshold: float = 0.35) -> None:
        self._required_frames = max(10, int(required_frames))
        self._shift_threshold = max(0.15, float(shift_threshold))
        self._drift_streak = 0

    def reset(self) -> None:
        self._drift_streak = 0

    def observe(self, landmarks: Optional[PostureLandmarks], baseline: BaselineConfig) -> bool:
        """Return True when sustained geometry shift indicates laptop lid or chair height changed."""
        if not baseline.calibrated or landmarks is None:
            self._drift_streak = 0
            return False

        scale = compute_face_scale(landmarks)
        ns_ratio = compute_nose_shoulder_ratio(landmarks)
        scale_shrink = (baseline.face_scale - scale) / max(baseline.face_scale, 0.05)
        ns_expand = (
            (ns_ratio - baseline.nose_shoulder_ratio) / max(baseline.nose_shoulder_ratio, 0.1)
            if ns_ratio is not None
            else 0.0
        )

        # Significant opposite-direction shift (moved much farther away or raised chair/lid)
        if scale_shrink > self._shift_threshold or ns_expand > self._shift_threshold:
            self._drift_streak += 1
        else:
            self._drift_streak = max(0, self._drift_streak - 1)

        return self._drift_streak >= self._required_frames
