"""Background worker thread executing webcam capture, MediaPipe inference, and posture state."""

from __future__ import annotations

from dataclasses import dataclass, replace
import threading
import time
from typing import Optional

from PIL import Image

from axisguard.alerts.engine import AlertDecision, AlertEngine, AlertState
from axisguard.config import AppConfig, ConfigManager
from axisguard.core.analytics import BreakReminder, SessionSummary, SessionTracker
from axisguard.core.calibration import (
    CalibrationManager,
    CalibrationProgress,
    CalibrationState,
    SetupDriftDetector,
)
from axisguard.core.metrics import (
    MetricSmoother,
    PostureEvaluation,
    ShoulderStabilityTracker,
    evaluate_posture,
)
from axisguard.logger import get_logger
from axisguard.ui.preview import bgr_to_pil_image, draw_posture_overlay
from axisguard.vision.camera import CameraCapture, CameraError
from axisguard.vision.landmarker import PostureLandmarker

_log = get_logger("core.worker")


@dataclass(frozen=True)
class WorkerSnapshot:
    """Thread-safe snapshot consumed by the Tkinter UI loop."""

    decision: AlertDecision
    evaluation: Optional[PostureEvaluation]
    calibration: CalibrationProgress
    drift_suggested: bool
    camera_error: str
    preview_image: Optional[Image.Image]
    fps: float
    session: SessionSummary
    break_reminder_due: bool = False
    break_remaining_sec: float = 2700.0


class PostureWorker:
    """Runs webcam capture and MediaPipe landmark inference off the UI thread."""

    def __init__(
        self,
        config_manager: ConfigManager,
        *,
        camera: Optional[CameraCapture] = None,
        landmarker: Optional[PostureLandmarker] = None,
        alert_engine: Optional[AlertEngine] = None,
        calibration_manager: Optional[CalibrationManager] = None,
        session_tracker: Optional[SessionTracker] = None,
    ) -> None:
        self._config_manager = config_manager
        self._config: AppConfig = replace(config_manager.config)
        self._state_lock = threading.Lock()
        self._snapshot_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

        self._camera = camera or CameraCapture(
            device_index=self._config.camera.device_index,
            width=self._config.camera.frame_width,
            height=self._config.camera.frame_height,
            target_fps=self._config.camera.target_fps,
        )
        self._landmarker = landmarker or PostureLandmarker(auto_download=True)
        self._alert_engine = alert_engine or AlertEngine()
        self._calibration = calibration_manager or CalibrationManager(config_manager=config_manager)
        self._session_tracker = session_tracker or SessionTracker()
        self._break_reminder = BreakReminder()
        self._smoother = MetricSmoother(window_size=self._config.smoothing_window)
        self._shoulder_tracker = ShoulderStabilityTracker()
        self._drift_detector = SetupDriftDetector()

        self._render_preview = bool(self._config.camera.preview_enabled)
        self._preview_frames_rendered = 0
        self._preview_frames_skipped = 0
        self._missing_landmark_frames = 0
        self._pending_camera_switch: Optional[int] = None
        self._camera_error = ""
        self._fps_actual = 0.0
        self._last_reconnect_attempt = 0.0
        self._reconnect_backoff_sec = 2.0

        self._latest_snapshot = WorkerSnapshot(
            decision=AlertDecision(
                state=AlertState.NO_SUBJECT,
                issue="",
                bad_duration_sec=0.0,
                grace_remaining_sec=self._config.thresholds.grace_period_sec,
                trigger_notification=False,
                new_alert_episode=False,
            ),
            evaluation=None,
            calibration=self._calibration.status(),
            drift_suggested=False,
            camera_error="",
            preview_image=None,
            fps=0.0,
            session=self._session_tracker.summary(),
        )

    def start(self) -> None:
        """Start the background capture and inference worker thread."""
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, name="axisguard-worker", daemon=True)
        self._thread.start()
        _log.info("Started posture worker thread")

    def stop(self, timeout: float = 3.0) -> None:
        """Signal worker thread to exit and release camera/model resources cleanly."""
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=timeout)
        self._camera.release()
        self._landmarker.close()
        self._session_tracker.finalize()
        _log.info("Stopped posture worker thread")

    def update_config(self, config: AppConfig) -> None:
        """Thread-safely apply updated thresholds, camera settings, and smoothing window."""
        with self._state_lock:
            old_cam = self._config.camera.device_index
            self._config = AppConfig.from_dict(config.to_dict())
            self._smoother.set_window_size(self._config.smoothing_window)
            self._camera.set_target_fps(self._config.camera.target_fps)
            if self._config.camera.device_index != old_cam:
                self._pending_camera_switch = self._config.camera.device_index

    def set_render_preview(self, enabled: bool) -> None:
        """Control whether annotated preview PIL images are produced for the UI."""
        with self._state_lock:
            self._render_preview = bool(enabled)
        if not enabled:
            with self._snapshot_lock:
                self._latest_snapshot = replace(self._latest_snapshot, preview_image=None)

    def start_calibration(self) -> None:
        """Trigger a fresh 3-second calibration countdown."""
        with self._state_lock:
            if self._alert_engine.is_paused:
                self._alert_engine.resume()
            self._drift_detector.reset()
            self._shoulder_tracker.reset()
            self._calibration.recalibrate(smoother=self._smoother)

    def set_writing_mode(self, enabled: bool) -> None:
        """Toggle Writing / Note-Taking Mode immediately on the worker thread."""
        with self._state_lock:
            self._config.thresholds.writing_mode = bool(enabled)
            self._shoulder_tracker.reset()
            self._alert_engine.reset()

    def reset_break_timer(self) -> None:
        """Reset the continuous study break timer immediately."""
        with self._state_lock:
            self._break_reminder.reset()

    def pause(self, duration_sec: Optional[float] = None) -> None:
        """Pause monitoring and release webcam hardware immediately for privacy."""
        with self._state_lock:
            self._alert_engine.pause(duration_sec=duration_sec)
            self._calibration.cancel()
        self._camera.release()

    def resume(self) -> None:
        """Resume posture monitoring."""
        with self._state_lock:
            self._alert_engine.resume()
            self._smoother.reset()
            self._shoulder_tracker.reset()

    def get_snapshot(self) -> WorkerSnapshot:
        """Return the latest immutable worker snapshot without blocking."""
        with self._snapshot_lock:
            return self._latest_snapshot

    def get_effective_config(self) -> AppConfig:
        """Return a thread-safe copy of the worker's active configuration (including baseline)."""
        with self._state_lock:
            return AppConfig.from_dict(self._config.to_dict())

    @property
    def preview_stats(self) -> tuple[int, int]:
        """Return ``(rendered_frames, skipped_frames)`` counters for verification."""
        with self._state_lock:
            return self._preview_frames_rendered, self._preview_frames_skipped

    def _publish_snapshot(self, snapshot: WorkerSnapshot) -> None:
        with self._snapshot_lock:
            self._latest_snapshot = snapshot

    def _run_loop(self) -> None:
        try:
            self._landmarker.initialize()
        except Exception as exc:
            _log.error("Failed to initialize MediaPipe models: %s", exc)
            self._camera_error = f"Model load failed: {exc}"

        frame_counter = 0
        fps_window_start = time.monotonic()
        last_break_tick = fps_window_start

        while not self._stop_event.is_set():
            now_tick = time.monotonic()
            break_dt = max(0.0, now_tick - last_break_tick)
            last_break_tick = now_tick
            with self._state_lock:
                cfg = self._config
                render_preview = self._render_preview and cfg.camera.preview_enabled
                pending_cam = self._pending_camera_switch
                self._pending_camera_switch = None
                paused = self._alert_engine.is_paused

            if paused:
                if self._camera.is_open:
                    self._camera.release()
                decision = self._alert_engine.update(None, cfg.thresholds)
                session = self._session_tracker.observe(decision)
                self._break_reminder.observe(
                    decision.state,
                    break_dt,
                    enabled=cfg.alerts.break_reminder_enabled,
                    interval_min=cfg.alerts.break_interval_min,
                )
                self._publish_snapshot(
                    WorkerSnapshot(
                        decision=decision,
                        evaluation=None,
                        calibration=self._calibration.status(),
                        drift_suggested=False,
                        camera_error="",
                        preview_image=None,
                        fps=0.0,
                        session=session,
                        break_reminder_due=False,
                        break_remaining_sec=self._break_reminder.remaining_sec(
                            cfg.alerts.break_interval_min
                        ),
                    )
                )
                self._stop_event.wait(0.20)
                continue

            if pending_cam is not None:
                self._camera.release()
                self._camera.set_device_index(pending_cam)
                self._last_reconnect_attempt = 0.0

            if not self._camera.is_open:
                now = time.monotonic()
                if (now - self._last_reconnect_attempt) >= self._reconnect_backoff_sec:
                    self._last_reconnect_attempt = now
                    try:
                        self._camera.open_or_raise()
                        self._camera_error = ""
                        self._reconnect_backoff_sec = 2.0
                    except CameraError as exc:
                        self._camera_error = str(exc)
                        self._reconnect_backoff_sec = min(10.0, self._reconnect_backoff_sec * 1.5)
                if not self._camera.is_open:
                    decision = self._alert_engine.update(None, cfg.thresholds)
                    session = self._session_tracker.observe(decision)
                    self._publish_snapshot(
                        WorkerSnapshot(
                            decision=decision,
                            evaluation=None,
                            calibration=self._calibration.status(),
                            drift_suggested=False,
                            camera_error=self._camera_error,
                            preview_image=None,
                            fps=0.0,
                            session=session,
                        )
                    )
                    self._stop_event.wait(0.25)
                    continue

            # Skip horizontal flip & RGB/PIL conversion when preview is hidden to minimize CPU/RAM
            mirror_frame = render_preview and cfg.camera.mirror_preview
            try:
                frame = self._camera.read_processed_frame(
                    mirror=mirror_frame,
                    stop_event=self._stop_event,
                )
            except CameraError as exc:
                self._camera_error = str(exc)
                self._smoother.reset()
                decision = self._alert_engine.update(None, cfg.thresholds)
                session = self._session_tracker.observe(decision)
                self._publish_snapshot(
                    WorkerSnapshot(
                        decision=decision,
                        evaluation=None,
                        calibration=self._calibration.status(),
                        drift_suggested=False,
                        camera_error=self._camera_error,
                        preview_image=None,
                        fps=0.0,
                        session=session,
                    )
                )
                self._stop_event.wait(0.15)
                continue

            if self._stop_event.is_set():
                break
            if frame is None:
                self._stop_event.wait(0.05)
                continue

            try:
                landmarks = (
                    self._landmarker.detect(frame, mirrored=mirror_frame)
                    if self._landmarker.is_initialized
                    else None
                )
            except Exception as exc:
                _log.warning("Landmark detection frame error: %s", exc)
                landmarks = None

            if landmarks is None:
                self._missing_landmark_frames += 1
                if self._missing_landmark_frames >= 10:
                    self._smoother.reset()
                    self._shoulder_tracker.reset()
                    self._drift_detector.reset()
            else:
                self._missing_landmark_frames = 0
            cal_progress = self._calibration.update(landmarks)

            if cal_progress.state == CalibrationState.COMPLETED and cal_progress.baseline is not None:
                with self._state_lock:
                    self._config.baseline = cal_progress.baseline
                    cfg = self._config
                    self._smoother.reset()
                    self._shoulder_tracker.reset()

            evaluation: Optional[PostureEvaluation] = None
            if landmarks is not None:
                evaluation = evaluate_posture(
                    landmarks,
                    cfg.baseline,
                    cfg.thresholds,
                    smoother=self._smoother,
                    shoulder_tracker=self._shoulder_tracker,
                )

            drift_suggested = self._drift_detector.observe(landmarks, cfg.baseline)
            decision = self._alert_engine.update(evaluation, cfg.thresholds)
            session = self._session_tracker.observe(decision, evaluation)
            break_due = self._break_reminder.observe(
                decision.state,
                break_dt,
                enabled=cfg.alerts.break_reminder_enabled,
                interval_min=cfg.alerts.break_interval_min,
            )

            preview_pil: Optional[Image.Image] = None
            if render_preview:
                annotated = draw_posture_overlay(frame, landmarks, evaluation, cfg.baseline)
                preview_pil = bgr_to_pil_image(annotated)
                with self._state_lock:
                    self._preview_frames_rendered += 1
            else:
                with self._state_lock:
                    self._preview_frames_skipped += 1

            frame_counter += 1
            now = time.monotonic()
            if (now - fps_window_start) >= 1.0:
                self._fps_actual = frame_counter / (now - fps_window_start)
                frame_counter = 0
                fps_window_start = now

            self._publish_snapshot(
                WorkerSnapshot(
                    decision=decision,
                    evaluation=evaluation,
                    calibration=cal_progress,
                    drift_suggested=drift_suggested,
                    camera_error="",
                    preview_image=preview_pil,
                    fps=self._fps_actual,
                    session=session,
                    break_reminder_due=break_due,
                    break_remaining_sec=self._break_reminder.remaining_sec(
                        cfg.alerts.break_interval_min
                    ),
                )
            )
