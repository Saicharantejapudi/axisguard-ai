"""MediaPipe FaceLandmarker and PoseLandmarker pipelines for real-time posture tracking."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import threading
import time
from typing import Optional

import cv2
import mediapipe as mp
from mediapipe.tasks.python import core as mp_core
from mediapipe.tasks.python import vision as mp_vision
import numpy as np

from axisguard.logger import get_logger
from axisguard.vision.model_manager import load_verified_model_bytes

_log = get_logger("vision.landmarker")

# Canonical FaceMesh landmark indices (478-point face landmarker)
_FACE_NOSE_TIP = 1
_FACE_LEFT_EYE_OUTER = 33
_FACE_LEFT_EYE_INNER = 133
_FACE_RIGHT_EYE_INNER = 362
_FACE_RIGHT_EYE_OUTER = 263
_FACE_LEFT_CHEEK = 234
_FACE_RIGHT_CHEEK = 454
_FACE_FOREHEAD = 10
_FACE_CHIN = 152


@dataclass(frozen=True)
class Point2D:
    """Normalized 2D landmark point in image space ([0.0, 1.0])."""

    x: float
    y: float
    visibility: float = 1.0


@dataclass(frozen=True)
class PostureLandmarks:
    """Extracted facial and upper-body landmarks for posture geometry calculation."""

    nose: Point2D
    left_eye: Point2D
    right_eye: Point2D
    left_ear: Optional[Point2D]
    right_ear: Optional[Point2D]
    left_shoulder: Optional[Point2D]
    right_shoulder: Optional[Point2D]
    face_width: float
    face_height: float
    interocular_dist: float
    mirrored: bool = True
    timestamp_ms: int = 0
    face_detected: bool = True
    pose_detected: bool = False


class PostureLandmarker:
    """Initializes and runs MediaPipe FaceLandmarker + PoseLandmarker in VIDEO mode."""

    def __init__(
        self,
        model_dir: Path | None = None,
        auto_download: bool = True,
        min_detection_confidence: float = 0.5,
        min_tracking_confidence: float = 0.5,
    ) -> None:
        self._model_dir = model_dir
        self._auto_download = auto_download
        self._min_det = float(min_detection_confidence)
        self._min_trk = float(min_tracking_confidence)
        self._lock = threading.Lock()
        self._face_landmarker: mp_vision.FaceLandmarker | None = None
        self._pose_landmarker: mp_vision.PoseLandmarker | None = None
        self._last_ts_ms = 0

    @property
    def is_initialized(self) -> bool:
        with self._lock:
            return self._face_landmarker is not None and self._pose_landmarker is not None

    def initialize(self) -> None:
        """Load SHA-256 verified models into memory and construct MediaPipe task runners."""
        with self._lock:
            if self._face_landmarker is not None and self._pose_landmarker is not None:
                return

            face_bytes = load_verified_model_bytes(
                "face", model_dir=self._model_dir, auto_download=self._auto_download
            )
            pose_bytes = load_verified_model_bytes(
                "pose", model_dir=self._model_dir, auto_download=self._auto_download
            )

            face_options = mp_vision.FaceLandmarkerOptions(
                base_options=mp_core.base_options.BaseOptions(model_asset_buffer=face_bytes),
                running_mode=mp_vision.RunningMode.VIDEO,
                num_faces=1,
                min_face_detection_confidence=self._min_det,
                min_face_presence_confidence=self._min_det,
                min_tracking_confidence=self._min_trk,
                output_face_blendshapes=False,
                output_facial_transformation_matrixes=False,
            )
            pose_options = mp_vision.PoseLandmarkerOptions(
                base_options=mp_core.base_options.BaseOptions(model_asset_buffer=pose_bytes),
                running_mode=mp_vision.RunningMode.VIDEO,
                num_poses=1,
                min_pose_detection_confidence=self._min_det,
                min_pose_presence_confidence=self._min_det,
                min_tracking_confidence=self._min_trk,
                output_segmentation_masks=False,
            )

            self._face_landmarker = mp_vision.FaceLandmarker.create_from_options(face_options)
            self._pose_landmarker = mp_vision.PoseLandmarker.create_from_options(pose_options)
            self._last_ts_ms = 0
            _log.info("Initialized MediaPipe FaceLandmarker and PoseLandmarker (VIDEO mode)")

    def _next_timestamp_ms(self) -> int:
        now_ms = int(time.monotonic() * 1000)
        if now_ms <= self._last_ts_ms:
            now_ms = self._last_ts_ms + 1
        self._last_ts_ms = now_ms
        return now_ms

    def detect(self, bgr_frame: np.ndarray, mirrored: bool = True) -> PostureLandmarks | None:
        """Run FaceLandmarker and PoseLandmarker on a BGR frame in RAM."""
        if bgr_frame is None or getattr(bgr_frame, "size", 0) == 0:
            return None

        with self._lock:
            if self._face_landmarker is None or self._pose_landmarker is None:
                self.initialize()
            assert self._face_landmarker is not None and self._pose_landmarker is not None

            rgb_frame = cv2.cvtColor(bgr_frame, cv2.COLOR_BGR2RGB)
            mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb_frame)
            ts_ms = self._next_timestamp_ms()

            face_res = self._face_landmarker.detect_for_video(mp_image, ts_ms)
            pose_res = self._pose_landmarker.detect_for_video(mp_image, ts_ms)

        face_lms = face_res.face_landmarks[0] if face_res.face_landmarks else None
        pose_lms = pose_res.pose_landmarks[0] if pose_res.pose_landmarks else None

        if face_lms is None and pose_lms is None:
            return None

        if face_lms is not None:
            nose = Point2D(face_lms[_FACE_NOSE_TIP].x, face_lms[_FACE_NOSE_TIP].y, 1.0)
            eye_a = Point2D(
                0.5 * (face_lms[_FACE_LEFT_EYE_OUTER].x + face_lms[_FACE_LEFT_EYE_INNER].x),
                0.5 * (face_lms[_FACE_LEFT_EYE_OUTER].y + face_lms[_FACE_LEFT_EYE_INNER].y),
                1.0,
            )
            eye_b = Point2D(
                0.5 * (face_lms[_FACE_RIGHT_EYE_OUTER].x + face_lms[_FACE_RIGHT_EYE_INNER].x),
                0.5 * (face_lms[_FACE_RIGHT_EYE_OUTER].y + face_lms[_FACE_RIGHT_EYE_INNER].y),
                1.0,
            )
            left_eye, right_eye = (eye_a, eye_b) if eye_a.x <= eye_b.x else (eye_b, eye_a)
            face_width = abs(face_lms[_FACE_RIGHT_CHEEK].x - face_lms[_FACE_LEFT_CHEEK].x)
            face_height = abs(face_lms[_FACE_CHIN].y - face_lms[_FACE_FOREHEAD].y)
        else:
            assert pose_lms is not None
            p_nose = pose_lms[mp_vision.PoseLandmark.NOSE]
            p_le = pose_lms[mp_vision.PoseLandmark.LEFT_EYE]
            p_re = pose_lms[mp_vision.PoseLandmark.RIGHT_EYE]
            nose = Point2D(p_nose.x, p_nose.y, getattr(p_nose, "visibility", 1.0) or 1.0)
            ea = Point2D(p_le.x, p_le.y, getattr(p_le, "visibility", 1.0) or 1.0)
            eb = Point2D(p_re.x, p_re.y, getattr(p_re, "visibility", 1.0) or 1.0)
            left_eye, right_eye = (ea, eb) if ea.x <= eb.x else (eb, ea)
            face_width = abs(right_eye.x - left_eye.x) * 2.2
            face_height = face_width * 1.25

        interocular = float(np.hypot(right_eye.x - left_eye.x, right_eye.y - left_eye.y))

        left_ear: Point2D | None = None
        right_ear: Point2D | None = None
        left_shoulder: Point2D | None = None
        right_shoulder: Point2D | None = None

        if pose_lms is not None:
            e1 = pose_lms[mp_vision.PoseLandmark.LEFT_EAR]
            e2 = pose_lms[mp_vision.PoseLandmark.RIGHT_EAR]
            ear_a = Point2D(e1.x, e1.y, float(getattr(e1, "visibility", 1.0) or 0.0))
            ear_b = Point2D(e2.x, e2.y, float(getattr(e2, "visibility", 1.0) or 0.0))
            left_ear, right_ear = (ear_a, ear_b) if ear_a.x <= ear_b.x else (ear_b, ear_a)

            s1 = pose_lms[mp_vision.PoseLandmark.LEFT_SHOULDER]
            s2 = pose_lms[mp_vision.PoseLandmark.RIGHT_SHOULDER]
            sh_a = Point2D(s1.x, s1.y, float(getattr(s1, "visibility", 1.0) or 0.0))
            sh_b = Point2D(s2.x, s2.y, float(getattr(s2, "visibility", 1.0) or 0.0))
            left_shoulder, right_shoulder = (sh_a, sh_b) if sh_a.x <= sh_b.x else (sh_b, sh_a)
        elif face_lms is not None:
            ca = Point2D(face_lms[_FACE_LEFT_CHEEK].x, face_lms[_FACE_LEFT_CHEEK].y, 0.8)
            cb = Point2D(face_lms[_FACE_RIGHT_CHEEK].x, face_lms[_FACE_RIGHT_CHEEK].y, 0.8)
            left_ear, right_ear = (ca, cb) if ca.x <= cb.x else (cb, ca)

        return PostureLandmarks(
            nose=nose,
            left_eye=left_eye,
            right_eye=right_eye,
            left_ear=left_ear,
            right_ear=right_ear,
            left_shoulder=left_shoulder,
            right_shoulder=right_shoulder,
            face_width=float(face_width),
            face_height=float(face_height),
            interocular_dist=interocular,
            mirrored=mirrored,
            timestamp_ms=ts_ms,
            face_detected=face_lms is not None,
            pose_detected=pose_lms is not None,
        )

    def close(self) -> None:
        """Close underlying MediaPipe native graphs."""
        with self._lock:
            if self._face_landmarker is not None:
                try:
                    self._face_landmarker.close()
                finally:
                    self._face_landmarker = None
            if self._pose_landmarker is not None:
                try:
                    self._pose_landmarker.close()
                finally:
                    self._pose_landmarker = None

    def __enter__(self) -> PostureLandmarker:
        self.initialize()
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()
