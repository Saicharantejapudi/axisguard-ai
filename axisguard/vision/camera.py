"""Webcam capture wrapper with 640x480 downscaling, FPS capping, and resource safety."""

from __future__ import annotations

import os
import threading
import time
from typing import Callable

import cv2
import numpy as np

from axisguard.logger import get_logger
from axisguard.security import clamp_int

_log = get_logger("vision.camera")


class CameraError(RuntimeError):
    """Base exception for webcam capture failures."""


class CameraNotFoundError(CameraError):
    """Raised when the requested camera device index cannot be opened."""


class CameraBusyError(CameraError):
    """Raised when the camera appears in use by another application or returns empty frames."""


class CameraReadError(CameraError):
    """Raised when consecutive frame reads fail after opening the camera."""


class FrameRateLimiter:
    """Monotonic-clock FPS limiter to keep CPU and battery drain minimal."""

    def __init__(self, target_fps: int = 18) -> None:
        self._target_fps = clamp_int(target_fps, 18, 1, 60)
        self._interval = 1.0 / float(self._target_fps)
        self._last_tick: float | None = None

    @property
    def target_fps(self) -> int:
        return self._target_fps

    def set_target_fps(self, target_fps: int) -> None:
        self._target_fps = clamp_int(target_fps, 18, 1, 60)
        self._interval = 1.0 / float(self._target_fps)

    def wait_for_next_slot(self, stop_event: threading.Event | None = None) -> bool:
        """Sleep remaining time until next frame interval.

        Returns False if ``stop_event`` is triggered while waiting.
        """
        now = time.monotonic()
        if self._last_tick is not None:
            elapsed = now - self._last_tick
            remaining = self._interval - elapsed
            if remaining > 0.0:
                if stop_event is not None:
                    if stop_event.wait(timeout=remaining):
                        return False
                else:
                    time.sleep(remaining)
        self._last_tick = time.monotonic()
        return True

    def reset(self) -> None:
        self._last_tick = None


def downscale_frame(frame: np.ndarray, target_width: int = 640, target_height: int = 480) -> np.ndarray:
    """Resize ``frame`` to at most ``(target_width, target_height)`` preserving aspect ratio or exact target."""
    h, w = frame.shape[:2]
    if w == target_width and h == target_height:
        return frame
    interpolation = cv2.INTER_AREA if (w > target_width or h > target_height) else cv2.INTER_LINEAR
    return cv2.resize(frame, (target_width, target_height), interpolation=interpolation)


class CameraCapture:
    """Thread-safe webcam capture wrapper.

    Frames are kept strictly in RAM, downscaled to 640x480, and never written to disk.
    """

    def __init__(
        self,
        device_index: int = 0,
        width: int = 640,
        height: int = 480,
        target_fps: int = 18,
        max_consecutive_failures: int = 15,
        capture_factory: Callable[..., cv2.VideoCapture] | None = None,
    ) -> None:
        self._device_index = clamp_int(device_index, 0, 0, 16)
        self._width = clamp_int(width, 640, 160, 1920)
        self._height = clamp_int(height, 480, 120, 1080)
        self._limiter = FrameRateLimiter(target_fps=target_fps)
        self._max_consecutive_failures = clamp_int(max_consecutive_failures, 15, 1, 120)
        self._capture_factory = capture_factory or cv2.VideoCapture
        self._cap: cv2.VideoCapture | None = None
        self._lock = threading.Lock()
        self._is_open = False
        self._consecutive_failures = 0

    def __enter__(self) -> CameraCapture:
        self.open_or_raise()
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.release()

    def __del__(self) -> None:
        try:
            self.release()
        except Exception:
            pass

    @property
    def device_index(self) -> int:
        return self._device_index

    @property
    def target_fps(self) -> int:
        return self._limiter.target_fps

    @property
    def is_open(self) -> bool:
        with self._lock:
            return self._is_open and self._cap is not None and self._cap.isOpened()

    def set_device_index(self, device_index: int) -> None:
        """Select a new camera index; caller should reopen if currently active."""
        self._device_index = clamp_int(device_index, 0, 0, 16)

    def set_target_fps(self, target_fps: int) -> None:
        self._limiter.set_target_fps(target_fps)

    def _create_capture(self, index: int) -> cv2.VideoCapture:
        if self._capture_factory is cv2.VideoCapture and os.name == "nt":
            cap = cv2.VideoCapture(index, cv2.CAP_DSHOW)
            if cap is not None and cap.isOpened():
                return cap
            if cap is not None:
                cap.release()
        return self._capture_factory(index)

    def open(self) -> bool:
        """Open the configured webcam device; returns True on success."""
        try:
            self.open_or_raise()
            return True
        except CameraError:
            return False

    def open_or_raise(self) -> None:
        """Open the webcam or raise a descriptive ``CameraError``."""
        with self._lock:
            self._release_unlocked()

            cap = self._create_capture(self._device_index)
            if cap is None or not cap.isOpened():
                if cap is not None:
                    try:
                        cap.release()
                    except Exception:
                        pass
                _log.warning("Camera index %d unavailable or busy", self._device_index)
                raise CameraNotFoundError(
                    f"Camera {self._device_index} could not be opened. "
                    "Close other apps using the webcam (Zoom/Teams/OBS) or check privacy settings."
                )

            cap.set(cv2.CAP_PROP_FRAME_WIDTH, float(self._width))
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, float(self._height))
            cap.set(cv2.CAP_PROP_FPS, float(self._limiter.target_fps))
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1.0)

            ok, probe = cap.read()
            if not ok or probe is None or getattr(probe, "size", 0) == 0:
                try:
                    cap.release()
                except Exception:
                    pass
                _log.warning("Camera index %d opened but appears busy (empty initial frame)", self._device_index)
                raise CameraBusyError(
                    f"Camera {self._device_index} is busy or blocked by another application."
                )

            self._cap = cap
            self._is_open = True
            self._consecutive_failures = 0
            self._limiter.reset()
            _log.info(
                "Opened camera index %d (%dx%d @ %d FPS)",
                self._device_index,
                self._width,
                self._height,
                self._limiter.target_fps,
            )

    def read_frame(self) -> np.ndarray | None:
        """Read a single raw BGR frame in memory, raising ``CameraReadError`` on sustained drop."""
        with self._lock:
            if self._cap is None or not self._is_open:
                return None

            ok, frame = self._cap.read()
            if not ok or frame is None or getattr(frame, "size", 0) == 0:
                self._consecutive_failures += 1
                if self._consecutive_failures >= self._max_consecutive_failures:
                    _log.error(
                        "Camera %d failed %d consecutive reads; releasing handle",
                        self._device_index,
                        self._consecutive_failures,
                    )
                    self._release_unlocked()
                    raise CameraReadError(
                        f"Lost webcam feed on camera {self._device_index} (disconnected or claimed by another app)."
                    )
                return None

            self._consecutive_failures = 0
            return frame

    def read_processed_frame(
        self,
        mirror: bool = True,
        stop_event: threading.Event | None = None,
    ) -> np.ndarray | None:
        """Rate-limit capture, read a frame, downscale to 640x480, and optionally mirror."""
        if not self._limiter.wait_for_next_slot(stop_event=stop_event):
            return None
        frame = self.read_frame()
        if frame is None:
            return None
        scaled = downscale_frame(frame, self._width, self._height)
        if mirror:
            scaled = cv2.flip(scaled, 1)
        return scaled

    def _release_unlocked(self) -> None:
        if self._cap is not None:
            try:
                self._cap.release()
            except Exception:
                pass
            finally:
                self._cap = None
                self._is_open = False
                self._consecutive_failures = 0
                self._limiter.reset()
                _log.info("Released camera index %d", self._device_index)

    def release(self) -> None:
        """Release the underlying webcam handle safely and idempotently."""
        with self._lock:
            self._release_unlocked()

    @staticmethod
    def enumerate_cameras(max_index: int = 4) -> list[int]:
        """Probe camera indices ``0..max_index`` and return available indices."""
        limit = clamp_int(max_index, 4, 0, 16)
        found: list[int] = []
        for idx in range(limit + 1):
            cap = (
                cv2.VideoCapture(idx, cv2.CAP_DSHOW)
                if os.name == "nt"
                else cv2.VideoCapture(idx)
            )
            try:
                if cap is not None and cap.isOpened():
                    found.append(idx)
            finally:
                if cap is not None:
                    cap.release()
        return found
