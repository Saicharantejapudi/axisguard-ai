"""Edge-case regression tests for missing webcam, mid-session disconnects, and landmark loss."""

from __future__ import annotations

from pathlib import Path
import time

import numpy as np

from axisguard.alerts.engine import AlertState
from axisguard.config import ConfigManager
from axisguard.core.worker import PostureWorker
from axisguard.vision.camera import CameraNotFoundError, CameraReadError
from tests.test_metrics import make_landmarks


class _FlakyCam:
    def __init__(self, fail_opens: int = 2, fail_read_after: int | None = None) -> None:
        self.fail_opens = fail_opens
        self.fail_read_after = fail_read_after
        self.open_attempts = 0
        self.reads = 0
        self._open = False

    @property
    def is_open(self) -> bool:
        return self._open

    def set_device_index(self, idx: int) -> None:
        pass

    def set_target_fps(self, fps: int) -> None:
        pass

    def open_or_raise(self) -> None:
        self.open_attempts += 1
        if self.open_attempts <= self.fail_opens:
            raise CameraNotFoundError("No webcam attached")
        self._open = True

    def read_processed_frame(self, mirror: bool = True, stop_event=None):
        self.reads += 1
        if self.fail_read_after is not None and self.reads >= self.fail_read_after:
            self._open = False
            raise CameraReadError("Webcam disconnected")
        time.sleep(0.01)
        return np.zeros((480, 640, 3), dtype=np.uint8)

    def release(self) -> None:
        self._open = False


class _ToggleLandmarker:
    is_initialized = True

    def __init__(self) -> None:
        self.return_landmarks = False

    def initialize(self) -> None:
        pass

    def detect(self, frame, mirrored: bool = True):
        if not self.return_landmarks:
            return None
        return make_landmarks(mirrored=mirrored)

    def close(self) -> None:
        pass


def test_missing_webcam_reports_error_and_recovers_gracefully(tmp_path: Path) -> None:
    cm = ConfigManager(tmp_path / "settings.json")
    cam = _FlakyCam(fail_opens=1)
    lm = _ToggleLandmarker()
    lm.return_landmarks = True

    w = PostureWorker(cm, camera=cam, landmarker=lm)
    w._reconnect_backoff_sec = 0.05
    w.start()
    try:
        deadline = time.monotonic() + 3.0
        recovered = False
        while time.monotonic() < deadline:
            snap = w.get_snapshot()
            if snap.decision.state == AlertState.GOOD and not snap.camera_error:
                recovered = True
                break
            time.sleep(0.05)
        assert recovered is True
    finally:
        w.stop()


def test_landmark_loss_resets_smoother_and_avoids_false_alerts(tmp_path: Path) -> None:
    cm = ConfigManager(tmp_path / "settings.json")
    cfg = cm.load()
    cfg.camera.preview_enabled = False
    cm.save(cfg)

    cam = _FlakyCam(fail_opens=0)
    lm = _ToggleLandmarker()
    lm.return_landmarks = False

    w = PostureWorker(cm, camera=cam, landmarker=lm)
    w._smoother.roll.update(42.0)
    w.start()
    try:
        deadline = time.monotonic() + 3.0
        cleared = False
        while time.monotonic() < deadline:
            snap = w.get_snapshot()
            if snap.decision.state == AlertState.NO_SUBJECT and w._smoother.roll.current is None:
                cleared = True
                break
            time.sleep(0.02)
        assert cleared is True
    finally:
        w.stop()


def test_mid_session_disconnect_handled_without_thread_crash(tmp_path: Path) -> None:
    cm = ConfigManager(tmp_path / "settings.json")
    cfg = cm.load()
    cfg.camera.preview_enabled = False
    cm.save(cfg)

    cam = _FlakyCam(fail_opens=0, fail_read_after=3)
    lm = _ToggleLandmarker()
    lm.return_landmarks = True

    w = PostureWorker(cm, camera=cam, landmarker=lm)
    w.start()
    try:
        deadline = time.monotonic() + 3.0
        disconnected = False
        while time.monotonic() < deadline:
            snap = w.get_snapshot()
            if snap.decision.state == AlertState.NO_SUBJECT and "disconnected" in snap.camera_error.lower():
                disconnected = True
                break
            time.sleep(0.02)
        assert disconnected is True
    finally:
        w.stop()
