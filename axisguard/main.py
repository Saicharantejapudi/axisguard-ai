"""Main application entry point wiring AxisGuard worker, UI, alerts, and tray."""

from __future__ import annotations

import argparse
import atexit
import os
from pathlib import Path
import sys
import threading
from typing import Optional

from axisguard import __app_name__, __version__
from axisguard.alerts.audio import AudioAlertPlayer
from axisguard.alerts.engine import AlertState
from axisguard.alerts.toast import WindowsToastNotifier
from axisguard.config import ConfigManager, get_resource_root
from axisguard.core.analytics import SessionTracker
from axisguard.core.calibration import CalibrationState
from axisguard.core.worker import PostureWorker
from axisguard.logger import configure_logging, get_logger
from axisguard.storage.database import PostureDatabase
from axisguard.ui.dashboard import AxisGuardDashboard
from axisguard.ui.edge_glow import ScreenEdgeGlow
from axisguard.ui.tray import SystemTrayController
from axisguard.ui.warning_pill import FloatingWarningPill
from axisguard.utils.single_instance import SingleInstanceGuard
from axisguard.utils.startup import is_launch_on_startup_enabled, set_launch_on_startup
from axisguard.vision.camera import CameraCapture

_log = get_logger("main")


class AxisGuardApp:
    """Coordinates lifecycle of dashboard, overlays, tray, alerts, and background worker."""

    def __init__(self, start_minimized: bool = False) -> None:
        configure_logging()
        _log.info("Starting %s v%s", __app_name__, __version__)

        self.config_manager = ConfigManager()
        self.config = self.config_manager.load()
        self.config.launch_on_startup = is_launch_on_startup_enabled()

        self.dashboard = AxisGuardDashboard(self.config_manager)
        self.dashboard.config.launch_on_startup = self.config.launch_on_startup
        self.dashboard.sync_controls_from_config()
        if start_minimized:
            self.dashboard.hide_to_tray()

        icon_path = get_resource_root() / "assets" / "axisguard.png"
        self.audio = AudioAlertPlayer(
            volume=self.config.alerts.audio_volume,
            enabled=self.config.alerts.audio_enabled,
            audio_mode=self.config.alerts.audio_mode,
            voice_language=self.config.alerts.voice_language,
        )
        self.toast = WindowsToastNotifier(
            app_id=__app_name__,
            enabled=self.config.alerts.toast_enabled,
            icon_path=icon_path if icon_path.is_file() else None,
        )
        self.pill = FloatingWarningPill(self.dashboard)
        self.edge_glow = ScreenEdgeGlow(self.dashboard)
        self.tray = SystemTrayController()
        self.db = PostureDatabase()
        self.session_tracker = SessionTracker(db=self.db)
        self.worker = PostureWorker(self.config_manager, session_tracker=self.session_tracker)

        self._shutting_down = False
        self._last_episode_ts: float = 0.0
        self._save_after_id: Optional[str] = None

        self._wire_callbacks()

    def _wire_callbacks(self) -> None:
        self.dashboard.set_preview_toggle_callback(self._on_preview_toggle)
        self.dashboard.set_config_changed_callback(self._on_config_changed)
        self.dashboard.set_action_callbacks(
            on_calibrate=self.worker.start_calibration,
            on_toggle_pause=self._on_toggle_pause,
            on_reset=self._on_reset_defaults,
            on_camera_change=self._on_camera_changed,
        )
        self.dashboard.set_history_callbacks(
            on_refresh=self._refresh_history_ui,
            on_clear=self._clear_history_ui,
            on_export_csv=self._export_history_csv_ui,
        )
        self.dashboard.set_startup_callback(self._on_startup_toggle)
        self.dashboard.set_writing_mode_callback(self._on_writing_mode_changed)
        self.dashboard.set_test_voice_callback(self._on_test_voice)
        self.dashboard.set_quit_callback(self.shutdown)

    def _on_preview_toggle(self, enabled: bool) -> None:
        self.config = self.dashboard.config
        self.worker.update_config(self.config)
        self.worker.set_render_preview(enabled and self.dashboard.is_window_visible)
        self.config_manager.save(self.config)

    def _on_config_changed(self, config) -> None:
        self.config = config
        self.audio.set_enabled(config.alerts.audio_enabled)
        self.audio.set_volume(config.alerts.audio_volume)
        self.audio.set_audio_mode(config.alerts.audio_mode)
        self.audio.set_voice_language(config.alerts.voice_language)
        self.tray.set_voice_language(config.alerts.voice_language)
        self.toast.set_enabled(config.alerts.toast_enabled)
        self.worker.update_config(config)
        self._schedule_debounced_save()

    def _schedule_debounced_save(self) -> None:
        if self._shutting_down:
            return
        if self._save_after_id is not None:
            try:
                self.dashboard.after_cancel(self._save_after_id)
            except Exception:
                pass
        self._save_after_id = self.dashboard.after(600, self._flush_settings)

    def _flush_settings(self) -> None:
        self._save_after_id = None
        try:
            effective = self.worker.get_effective_config()
            if effective.baseline.calibrated:
                self.dashboard.config.baseline = effective.baseline
            self.config_manager.save(self.dashboard.config)
        except Exception as exc:
            _log.warning("Failed persisting settings: %s", exc)

    def _on_toggle_pause(self) -> None:
        snap = self.worker.get_snapshot()
        if snap.decision.state == AlertState.PAUSED:
            self.worker.resume()
        else:
            self.worker.pause(duration_sec=15 * 60)

    def _on_reset_defaults(self) -> None:
        self.config = self.dashboard.config
        self._on_config_changed(self.config)
        self.worker.set_render_preview(self.config.camera.preview_enabled and self.dashboard.is_window_visible)

    def _on_camera_changed(self, device_index: int) -> None:
        self.config.camera.device_index = device_index
        self.worker.update_config(self.config)
        self.config_manager.save(self.config)

    def _refresh_history_ui(self) -> None:
        try:
            agg = self.db.get_aggregate_stats()
            recent = self.db.get_recent_sessions(limit=15)
            self.dashboard.update_history_panel(agg, recent)
        except Exception as exc:
            _log.warning("Failed refreshing history UI: %s", exc)

    def _clear_history_ui(self) -> None:
        try:
            self.db.clear_all_history()
            self.session_tracker.reset_for_new_session()
            self._refresh_history_ui()
        except Exception as exc:
            _log.warning("Failed clearing history: %s", exc)

    def _export_history_csv_ui(self) -> str:
        try:
            out_path = self.db.export_sessions_csv()
            return f"Exported CSV: {out_path.name}"
        except Exception as exc:
            _log.warning("Failed exporting CSV: %s", exc)
            return "Export failed — check logs"

    def _on_test_voice(self) -> None:
        self.audio.set_volume(self.dashboard.config.alerts.audio_volume)
        self.audio.set_voice_language(self.dashboard.config.alerts.voice_language)
        self.audio.play_test_voice()

    def _on_startup_toggle(self, enabled: bool) -> bool:
        return set_launch_on_startup(enabled, minimized=True)

    def _on_writing_mode_changed(self, enabled: bool) -> None:
        self.config.thresholds.writing_mode = bool(enabled)
        self.worker.set_writing_mode(enabled)
        self.tray.set_writing_mode(enabled)

    def _handle_tray_actions(self) -> None:
        for action, payload in self.tray.drain_actions():
            if action == "open_dashboard":
                self.dashboard.show_from_tray()
            elif action == "calibrate":
                self.dashboard.show_from_tray()
                self.worker.start_calibration()
            elif action == "toggle_writing_mode":
                new_val = not bool(self.dashboard.config.thresholds.writing_mode)
                self.dashboard.set_writing_mode_ui(new_val)
                self._on_writing_mode_changed(new_val)
                self._schedule_debounced_save()
            elif action == "toggle_voice_lang":
                cur_lang = self.dashboard.config.alerts.voice_language
                new_lang = "en" if cur_lang == "te" else "te"
                self.dashboard.set_voice_language_ui(new_lang)
                self.audio.set_voice_language(new_lang)
                self.tray.set_voice_language(new_lang)
                self._schedule_debounced_save()
            elif action == "reset_break_timer":
                self.worker.reset_break_timer()
            elif action == "pause":
                dur = float(payload) if isinstance(payload, (int, float)) else 900.0
                self.worker.pause(duration_sec=dur)
            elif action == "resume":
                self.worker.resume()
            elif action == "quit":
                self.shutdown()
                return

    def _poll_worker(self) -> None:
        if self._shutting_down:
            return

        self._handle_tray_actions()
        if self._shutting_down:
            return

        visible = self.dashboard.is_window_visible
        self.worker.set_render_preview(
            visible and self.dashboard.is_live_tab_active and self.config.camera.preview_enabled
        )

        snap = self.worker.get_snapshot()
        decision = snap.decision

        self.tray.set_status(
            decision.state,
            decision.issue,
            writing_mode=decision.writing_mode,
            voice_language=self.config.alerts.voice_language,
        )

        if snap.calibration.state == CalibrationState.COMPLETED and snap.calibration.baseline is not None:
            self.dashboard.config.baseline = snap.calibration.baseline
            self.config.baseline = snap.calibration.baseline

        # Update floating warning pill & subtle screen-edge glow
        if decision.state == AlertState.ALERTING:
            if self.config.alerts.pill_enabled:
                self.pill.show_issue(decision.issue, is_warning_only=False)
            else:
                self.pill.hide()
            if self.config.alerts.edge_glow_enabled:
                self.edge_glow.show()
            else:
                self.edge_glow.hide()
        else:
            self.pill.hide()
            self.edge_glow.hide()

        if decision.trigger_notification:
            self.audio.play_alert(decision.issue)
            self.toast.notify("AxisGuard Posture Alert", decision.issue or "Please straighten your posture.")

        if snap.break_reminder_due:
            self.audio.play_alert("Study Break Reminder")
            self.toast.notify(
                "AxisGuard Study Break",
                f"{self.config.alerts.break_interval_min} min active — stand up and stretch!",
            )

        if visible:
            self.dashboard.set_status(
                decision.state,
                decision.issue,
                writing_mode=decision.writing_mode,
                shoulder_dampened=bool(snap.evaluation and snap.evaluation.shoulder_dampened),
            )
            self.dashboard.set_paused_ui(
                decision.state == AlertState.PAUSED,
                decision.paused_remaining_sec,
            )
            self.dashboard.update_calibration_progress(snap.calibration, snap.drift_suggested)
            self.dashboard.update_session_summary(snap.session, snap.break_remaining_sec)

            if snap.evaluation is not None:
                self.dashboard.update_metric_cards(
                    snap.evaluation.roll_delta_deg,
                    snap.evaluation.slouch_score,
                    snap.evaluation.shoulder_delta,
                    fps=snap.fps,
                    writing_mode=snap.evaluation.writing_mode,
                    shoulder_sustained=snap.evaluation.shoulder_sustained,
                )

            if snap.camera_error:
                self.dashboard.clear_preview(snap.camera_error)
            elif snap.preview_image is not None and self.config.camera.preview_enabled:
                self.dashboard.update_preview_image(snap.preview_image)

        self.dashboard.after(50, self._poll_worker)

    def run(self) -> int:
        """Start tray, worker thread, and Tkinter event loop."""
        atexit.register(self.shutdown)

        def _probe_cameras() -> None:
            try:
                cameras = CameraCapture.enumerate_cameras(max_index=3)
                if not self._shutting_down:
                    self.dashboard.after(0, lambda: self.dashboard.update_camera_choices(cameras))
            except Exception:
                pass

        threading.Thread(target=_probe_cameras, name="axisguard-cam-probe", daemon=True).start()

        self.tray.start()
        self.worker.start()
        self.dashboard.after(50, self._poll_worker)
        try:
            self.dashboard.mainloop()
        finally:
            self.shutdown()
        return 0

    def shutdown(self) -> None:
        """Gracefully stop background threads, release camera, and persist settings."""
        if self._shutting_down:
            return
        self._shutting_down = True
        _log.info("Shutting down %s cleanly", __app_name__)

        if self._save_after_id is not None:
            try:
                self.dashboard.after_cancel(self._save_after_id)
            except Exception:
                pass
            self._save_after_id = None

        self._flush_settings()

        self.worker.stop()
        self.db.close()
        self.tray.stop()
        self.audio.close()
        self.toast.close()
        try:
            self.pill.destroy()
            self.edge_glow.destroy()
            self.dashboard.destroy()
        except Exception:
            pass


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="axisguard", description="AxisGuard local posture monitor")
    parser.add_argument("--minimized", action="store_true", help="Start minimized to the system tray")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Launch the AxisGuard desktop application."""
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    args = parse_args(argv if argv is not None else sys.argv[1:])

    guard = SingleInstanceGuard()
    if not guard.acquire():
        if os.name == "nt":
            try:
                import ctypes

                ctypes.WinDLL("user32").MessageBoxW(
                    0,
                    "AxisGuard is already running in your Windows System Tray.",
                    "AxisGuard",
                    0x40,
                )
            except Exception:
                pass
        return 0

    try:
        app = AxisGuardApp(start_minimized=args.minimized)
        return app.run()
    finally:
        guard.release()


if __name__ == "__main__":
    raise SystemExit(main())
