"""Webcam capture wrapper with validated device selection and in-memory-only frame handling."""

from __future__ import annotations

import os
import threading
from typing import Callable

import cv2
import numpy as np

from axisguard.logger import get_logger
from axisguard.security import clamp_int

_log = get_logger("vision.camera")


class CameraCapture:
    """Thread-safe webcam capture wrapper.

    Frames are kept strictly in RAM and never written to disk.
    """

    def __init__(
        self,
        device_index: int = 0,
        width: int = 640,
        height: int = 480,
        capture_factory: Callable[..., cv2.VideoCapture] | None = None,
    ) -> None:
        self._device_index = clamp_int(device_index, 0, 0, 16)
        self._width = clamp_int(width, 640, 160, 1920)
        self._height = clamp_int(height, 480, 120, 1080)
        self._capture_factory = capture_factory or cv2.VideoCapture
        self._cap: cv2.VideoCapture | None = None
        self._lock = threading.Lock()
        self._is_open = False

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
        """Open the configured webcam device."""
        with self._lock:
            if self._cap is not None:
                try:
                    self._cap.release()
                except Exception:
                    pass
                self._cap = None
                self._is_open = False

            cap = self._create_capture(self._device_index)
            if cap is None or not cap.isOpened():
                if cap is not None:
                    cap.release()
                _log.warning("Failed to open camera index %d", self._device_index)
                return False

            cap.set(cv2.CAP_PROP_FRAME_WIDTH, float(self._width))
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, float(self._height))
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1.0)
            self._cap = cap
            self._is_open = True
            _log.info("Opened camera index %d (%dx%d)", self._device_index, self._width, self._height)
            return True

    def read_frame(self) -> np.ndarray | None:
        """Read a single BGR frame in memory, returning None if unavailable."""
        with self._lock:
            if self._cap is None or not self._is_open:
                return None
            ok, frame = self._cap.read()
            if not ok or frame is None or frame.size == 0:
                return None
            return frame

    def release(self) -> None:
        """Release the underlying webcam handle."""
        with self._lock:
            if self._cap is not None:
                try:
                    self._cap.release()
                finally:
                    self._cap = None
                    self._is_open = False
                _log.info("Released camera index %d", self._device_index)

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
