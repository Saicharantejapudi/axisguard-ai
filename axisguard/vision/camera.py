"""Webcam capture wrapper with busy-error handling and guaranteed resource release."""

from __future__ import annotations

import os
import threading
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


class CameraCapture:
    """Thread-safe webcam capture wrapper.

    Frames are kept strictly in RAM and never written to disk.
    """

    def __init__(
        self,
        device_index: int = 0,
        width: int = 640,
        height: int = 480,
        max_consecutive_failures: int = 15,
        capture_factory: Callable[..., cv2.VideoCapture] | None = None,
    ) -> None:
        self._device_index = clamp_int(device_index, 0, 0, 16)
        self._width = clamp_int(width, 640, 160, 1920)
        self._height = clamp_int(height, 480, 120, 1080)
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
    def is_open(self) -> bool:
        with self._lock:
            return self._is_open and self._cap is not None and self._cap.isOpened()

    def set_device_index(self, device_index: int) -> None:
        """Select a new camera index; caller should reopen if currently active."""
        self._device_index = clamp_int(device_index, 0, 0, 16)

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
            _log.info("Opened camera index %d (%dx%d)", self._device_index, self._width, self._height)

    def read_frame(self) -> np.ndarray | None:
        """Read a single BGR frame in memory, raising ``CameraReadError`` on sustained drop."""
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
