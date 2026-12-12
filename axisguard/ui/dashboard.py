"""Dark-mode CustomTkinter main dashboard window for AxisGuard."""

from __future__ import annotations

from typing import Callable, Optional

import customtkinter as ctk
from PIL import Image

from axisguard import __app_name__, __version__
from axisguard.alerts.engine import AlertState
from axisguard.config import AppConfig, ConfigManager, get_resource_root
from axisguard.core.analytics import SessionSummary
from axisguard.core.calibration import CalibrationProgress, CalibrationState
from axisguard.storage.database import AggregateStats, SessionRecord
from axisguard.ui.theme import (
    FONT_BADGE,
    FONT_BODY,
    FONT_METRIC,
    FONT_SECTION,
    FONT_SMALL,
    FONT_SUBTITLE,
    FONT_TINY,
    FONT_TITLE,
    PALETTE,
)


STATUS_STYLES: dict[AlertState, tuple[str, str, str]] = {
    AlertState.GOOD: ("Good Posture", PALETTE.good, PALETTE.good_bg),
    AlertState.GRACE_PERIOD: ("Adjust Posture", PALETTE.warning, PALETTE.warning_bg),
    AlertState.ALERTING: ("Posture Alert", PALETTE.alert, PALETTE.alert_bg),
    AlertState.PAUSED: ("Paused", PALETTE.paused, PALETTE.paused_bg),
    AlertState.NO_SUBJECT: ("Waiting for Face", PALETTE.paused, PALETTE.paused_bg),
}


class AxisGuardDashboard(ctk.CTk):
    """Main dark-mode desktop dashboard displaying live posture status and telemetry."""

    def __init__(self, config_manager: ConfigManager | None = None) -> None:
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")
        super().__init__(fg_color=PALETTE.bg_root)

        self.config_manager = config_manager or ConfigManager()
        self.config: AppConfig = self.config_manager.load()
        self._preview_toggle_cb: Optional[Callable[[bool], None]] = None
        self._config_changed_cb: Optional[Callable[[AppConfig], None]] = None
        self._calibrate_cb: Optional[Callable[[], None]] = None
        self._toggle_pause_cb: Optional[Callable[[], None]] = None
        self._reset_cb: Optional[Callable[[], None]] = None
        self._camera_change_cb: Optional[Callable[[int], None]] = None
        self._quit_cb: Optional[Callable[[], None]] = None
        self._clear_history_cb: Optional[Callable[[], None]] = None
        self._refresh_history_cb: Optional[Callable[[], None]] = None
        self._export_csv_cb: Optional[Callable[[], str]] = None
        self._startup_toggle_cb: Optional[Callable[[bool], bool]] = None
        self._writing_mode_cb: Optional[Callable[[bool], None]] = None
        self._test_voice_cb: Optional[Callable[[], None]] = None
        self._is_paused_ui = False
        self._is_hidden_to_tray = False
        self._quitting = False
        self._current_ctk_image: Optional[ctk.CTkImage] = None

        self._apply_window_icon()
        self.protocol("WM_DELETE_WINDOW", self._on_window_close_requested)
        self.bind("<Unmap>", self._on_window_unmap)
        self._bind_shortcuts()

        self.title(f"{__app_name__} v{__version__}")
        self.geometry("1040x700")
        self.minsize(920, 620)

        self.grid_columnconfigure(0, weight=3)
        self.grid_columnconfigure(1, weight=2)
        self.grid_rowconfigure(1, weight=1)

        self._build_header()
        self._build_left_column()
        self._build_right_column()

    def _build_header(self) -> None:
        header = ctk.CTkFrame(
            self,
            fg_color=PALETTE.bg_surface,
            border_color=PALETTE.border_subtle,
            border_width=1,
            corner_radius=14,
        )
        header.grid(row=0, column=0, columnspan=2, sticky="ew", padx=16, pady=(16, 10))
        header.grid_columnconfigure(0, weight=1)

        brand_box = ctk.CTkFrame(header, fg_color="transparent")
        brand_box.grid(row=0, column=0, sticky="w", padx=16, pady=12)

        ctk.CTkLabel(
            brand_box,
            text="AxisGuard",
            font=FONT_TITLE,
            text_color=PALETTE.text_primary,
        ).pack(side="left")

        ctk.CTkLabel(
            brand_box,
            text="Local-First Posture Monitor",
            font=FONT_SUBTITLE,
            text_color=PALETTE.text_secondary,
        ).pack(side="left", padx=(12, 0))

        right_badges = ctk.CTkFrame(header, fg_color="transparent")
        right_badges.grid(row=0, column=1, sticky="e", padx=16, pady=12)

        self.privacy_badge = ctk.CTkLabel(
            right_badges,
            text="On-Device Only",
            font=FONT_SMALL,
            text_color=PALETTE.good,
            fg_color=PALETTE.good_bg,
            corner_radius=12,
            padx=12,
            pady=5,
        )
        self.privacy_badge.pack(side="left", padx=(0, 8))

        self.writing_badge = ctk.CTkLabel(
            right_badges,
            text="Writing Mode",
            font=FONT_SMALL,
            text_color=PALETTE.text_muted,
            fg_color=PALETTE.paused_bg,
            corner_radius=12,
            padx=10,
            pady=5,
        )
        self.writing_badge.pack(side="left", padx=(0, 8))

        self.status_badge = ctk.CTkLabel(
            right_badges,
            text="●  Initializing",
            font=FONT_BADGE,
            text_color=PALETTE.text_primary,
            fg_color=PALETTE.paused_bg,
            corner_radius=14,
            padx=14,
            pady=6,
        )
        self.status_badge.pack(side="left")

    def _build_left_column(self) -> None:
        self.left_panel = ctk.CTkFrame(
            self,
            fg_color=PALETTE.bg_surface,
            border_color=PALETTE.border_subtle,
            border_width=1,
            corner_radius=14,
        )
        self.left_panel.grid(row=1, column=0, sticky="nsew", padx=(16, 8), pady=(0, 16))
        self.left_panel.grid_columnconfigure(0, weight=1)
        self.left_panel.grid_rowconfigure(0, weight=1)

        self.left_tabs = ctk.CTkTabview(
            self.left_panel,
            fg_color=PALETTE.bg_surface,
            segmented_button_fg_color=PALETTE.bg_card,
            segmented_button_selected_color=PALETTE.accent_blue,
            segmented_button_selected_hover_color=PALETTE.accent_blue_hover,
            segmented_button_unselected_color=PALETTE.bg_card,
            text_color=PALETTE.text_primary,
            command=self._on_tab_changed,
        )
        self.left_tabs.grid(row=0, column=0, sticky="nsew", padx=10, pady=(4, 10))
        live_tab = self.left_tabs.add("Live Monitor")
        history_tab = self.left_tabs.add("Session History")

        live_tab.grid_columnconfigure(0, weight=1)
        live_tab.grid_rowconfigure(1, weight=1)

        top_bar = ctk.CTkFrame(live_tab, fg_color="transparent")
        top_bar.grid(row=0, column=0, sticky="ew", padx=6, pady=(4, 8))
        top_bar.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            top_bar,
            text="Posture Feed",
            font=FONT_SECTION,
            text_color=PALETTE.text_primary,
        ).grid(row=0, column=0, sticky="w")

        self.fps_badge = ctk.CTkLabel(
            top_bar,
            text="640×480 · Standby",
            font=FONT_TINY,
            text_color=PALETTE.text_muted,
            fg_color=PALETTE.bg_card,
            corner_radius=8,
            padx=8,
            pady=3,
        )
        self.fps_badge.grid(row=0, column=1, sticky="e", padx=(0, 12))

        self.preview_var = ctk.BooleanVar(value=self.config.camera.preview_enabled)
        self.preview_switch = ctk.CTkSwitch(
            top_bar,
            text="Live Preview",
            variable=self.preview_var,
            command=self._on_preview_toggled,
            font=FONT_SMALL,
            text_color=PALETTE.text_secondary,
            progress_color=PALETTE.accent_blue,
        )
        self.preview_switch.grid(row=0, column=2, sticky="e")

        self.preview_placeholder = ctk.CTkFrame(
            live_tab,
            fg_color=PALETTE.bg_card,
            border_color=PALETTE.border_subtle,
            border_width=1,
            corner_radius=12,
        )
        self.preview_placeholder.grid(row=1, column=0, sticky="nsew", padx=6, pady=(0, 10))
        self.preview_placeholder.grid_rowconfigure(0, weight=1)
        self.preview_placeholder.grid_columnconfigure(0, weight=1)

        self.preview_label = ctk.CTkLabel(
            self.preview_placeholder,
            text="Camera standby — waiting for worker",
            font=FONT_BODY,
            text_color=PALETTE.text_secondary,
        )
        self.preview_label.grid(row=0, column=0, sticky="nsew", padx=8, pady=8)

        metrics_row = ctk.CTkFrame(live_tab, fg_color="transparent")
        metrics_row.grid(row=2, column=0, sticky="ew", padx=6, pady=(0, 8))
        for col in range(3):
            metrics_row.grid_columnconfigure(col, weight=1)

        self.roll_value_label = self._create_metric_card(metrics_row, 0, "Head Roll", "0.0°")
        self.slouch_value_label = self._create_metric_card(metrics_row, 1, "Forward Slouch", "0%")
        self.shoulder_value_label = self._create_metric_card(metrics_row, 2, "Shoulder Offset", "0%")

        summary_strip = ctk.CTkFrame(
            live_tab,
            fg_color=PALETTE.bg_card,
            border_color=PALETTE.border_subtle,
            border_width=1,
            corner_radius=12,
        )
        summary_strip.grid(row=3, column=0, sticky="ew", padx=6, pady=(0, 4))
        for col in range(5):
            summary_strip.grid_columnconfigure(col, weight=1)

        self.sess_duration_lbl = self._create_compact_stat(summary_strip, 0, "Study Time", "00:00")
        self.sess_score_lbl = self._create_compact_stat(summary_strip, 1, "Good Posture", "100%")
        self.sess_alerts_lbl = self._create_compact_stat(summary_strip, 2, "Alerts", "0")
        self.sess_issue_lbl = self._create_compact_stat(summary_strip, 3, "Top Issue", "None")
        self.sess_break_lbl = self._create_compact_stat(summary_strip, 4, "Next Break", "45m")

        # Session History Tab
        history_tab.grid_columnconfigure(0, weight=1)
        history_tab.grid_rowconfigure(2, weight=1)

        hist_header = ctk.CTkFrame(history_tab, fg_color="transparent")
        hist_header.grid(row=0, column=0, sticky="ew", padx=6, pady=(6, 8))
        hist_header.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            hist_header,
            text="Local Study Sessions (Private SQLite)",
            font=FONT_SECTION,
            text_color=PALETTE.text_primary,
        ).grid(row=0, column=0, sticky="w")

        ctk.CTkButton(
            hist_header,
            text="Export CSV",
            width=92,
            height=28,
            font=FONT_SMALL,
            fg_color=PALETTE.bg_elevated,
            command=self._handle_export_csv,
        ).grid(row=0, column=1, padx=(0, 8))

        ctk.CTkButton(
            hist_header,
            text="Refresh",
            width=84,
            height=28,
            font=FONT_SMALL,
            fg_color=PALETTE.bg_elevated,
            command=self._handle_refresh_history,
        ).grid(row=0, column=2, padx=(0, 8))

        ctk.CTkButton(
            hist_header,
            text="Clear History",
            width=104,
            height=28,
            font=FONT_SMALL,
            fg_color=PALETTE.alert_bg,
            hover_color="#4B181E",
            text_color=PALETTE.alert,
            command=self._handle_clear_history,
        ).grid(row=0, column=3)

        self.agg_summary_label = ctk.CTkLabel(
            history_tab,
            text="All-time: 0 sessions · 100% good posture · 0 alerts",
            font=FONT_SMALL,
            text_color=PALETTE.text_secondary,
            anchor="w",
        )
        self.agg_summary_label.grid(row=1, column=0, sticky="ew", padx=8, pady=(0, 8))

        self.history_list_frame = ctk.CTkScrollableFrame(
            history_tab,
            fg_color=PALETTE.bg_card,
            border_color=PALETTE.border_subtle,
            border_width=1,
            corner_radius=12,
        )
        self.history_list_frame.grid(row=2, column=0, sticky="nsew", padx=6, pady=(0, 6))
        self.history_list_frame.grid_columnconfigure(0, weight=1)

    def _create_compact_stat(self, parent: ctk.CTkFrame, column: int, label: str, initial: str) -> ctk.CTkLabel:
        box = ctk.CTkFrame(parent, fg_color="transparent")
        box.grid(row=0, column=column, sticky="ew", padx=10, pady=8)
        ctk.CTkLabel(box, text=label, font=FONT_TINY, text_color=PALETTE.text_secondary).pack(anchor="w")
        val = ctk.CTkLabel(box, text=initial, font=("Segoe UI", 14, "bold"), text_color=PALETTE.text_primary)
        val.pack(anchor="w")
        return val

    def _create_metric_card(self, parent: ctk.CTkFrame, column: int, title: str, initial: str) -> ctk.CTkLabel:
        card = ctk.CTkFrame(
            parent,
            fg_color=PALETTE.bg_card,
            border_color=PALETTE.border_subtle,
            border_width=1,
            corner_radius=12,
        )
        padx = (0, 6) if column == 0 else ((6, 0) if column == 2 else (6, 6))
        card.grid(row=0, column=column, sticky="ew", padx=padx)
        ctk.CTkLabel(card, text=title, font=FONT_SMALL, text_color=PALETTE.text_secondary).pack(
            anchor="w", padx=12, pady=(10, 2)
        )
        val_lbl = ctk.CTkLabel(card, text=initial, font=FONT_METRIC, text_color=PALETTE.text_primary)
        val_lbl.pack(anchor="w", padx=12, pady=(0, 10))
        return val_lbl

    def _build_right_column(self) -> None:
        self.right_panel = ctk.CTkScrollableFrame(
            self,
            fg_color=PALETTE.bg_surface,
            border_color=PALETTE.border_subtle,
            border_width=1,
            corner_radius=14,
        )
        self.right_panel.grid(row=1, column=1, sticky="nsew", padx=(8, 16), pady=(0, 16))
        self.right_panel.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            self.right_panel,
            text="Controls & Calibration",
            font=FONT_SECTION,
            text_color=PALETTE.text_primary,
        ).grid(row=0, column=0, sticky="w", padx=12, pady=(10, 8))

        self.issue_hint_label = ctk.CTkLabel(
            self.right_panel,
            text="Status: Ready",
            font=FONT_BODY,
            text_color=PALETTE.text_secondary,
            anchor="w",
        )
        self.issue_hint_label.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 10))

        self._build_actions_card(row=2)
        self._build_sensitivity_card(row=3)
        self._build_alerts_card(row=4)
        self._build_system_card(row=5)

        self.shortcuts_footer = ctk.CTkLabel(
            self.right_panel,
            text="Shortcuts: Ctrl+Shift+C Calibrate · Ctrl+Shift+P Pause · Ctrl+Shift+W Writing Mode · Ctrl+Shift+V Preview",
            font=FONT_TINY,
            text_color=PALETTE.text_muted,
            wraplength=330,
            justify="left",
            anchor="w",
        )
        self.shortcuts_footer.grid(row=6, column=0, sticky="ew", padx=12, pady=(4, 12))

    def _bind_shortcuts(self) -> None:
        for seq in ("<Control-Shift-C>", "<Control-Shift-c>"):
            self.bind(seq, lambda _e: self._handle_calibrate_click())
        for seq in ("<Control-Shift-P>", "<Control-Shift-p>"):
            self.bind(seq, lambda _e: self._handle_pause_click())
        for seq in ("<Control-Shift-W>", "<Control-Shift-w>"):
            self.bind(seq, lambda _e: self._toggle_writing_shortcut())
        for seq in ("<Control-Shift-V>", "<Control-Shift-v>"):
            self.bind(seq, lambda _e: self._toggle_preview_shortcut())

    def _toggle_writing_shortcut(self) -> None:
        self.writing_mode_var.set(not bool(self.writing_mode_var.get()))
        self._on_writing_mode_toggled()

    def _toggle_preview_shortcut(self) -> None:
        self.preview_var.set(not bool(self.preview_var.get()))
        self._on_preview_toggled()

    def _build_actions_card(self, row: int) -> None:
        card = ctk.CTkFrame(
            self.right_panel,
            fg_color=PALETTE.bg_card,
            border_color=PALETTE.border_subtle,
            border_width=1,
            corner_radius=12,
        )
        card.grid(row=row, column=0, sticky="ew", padx=8, pady=(0, 12))
        card.grid_columnconfigure((0, 1), weight=1)

        self.calibrate_btn = ctk.CTkButton(
            card,
            text="Calibrate Good Posture",
            height=40,
            corner_radius=10,
            font=("Segoe UI", 13, "bold"),
            fg_color=PALETTE.accent_blue,
            hover_color=PALETTE.accent_blue_hover,
            command=self._handle_calibrate_click,
        )
        self.calibrate_btn.grid(row=0, column=0, columnspan=2, sticky="ew", padx=12, pady=(12, 8))

        self.cal_progress = ctk.CTkProgressBar(
            card,
            height=6,
            progress_color=PALETTE.accent_cyan,
            fg_color=PALETTE.bg_elevated,
        )
        self.cal_progress.set(1.0 if self.config.baseline.calibrated else 0.0)
        self.cal_progress.grid(row=1, column=0, columnspan=2, sticky="ew", padx=12, pady=(0, 6))

        cal_text = (
            "Personal baseline calibrated"
            if self.config.baseline.calibrated
            else "Tip: Click Calibrate while sitting upright (3s countdown)"
        )
        self.calibration_status_label = ctk.CTkLabel(
            card,
            text=cal_text,
            font=FONT_SMALL,
            text_color=PALETTE.good if self.config.baseline.calibrated else PALETTE.text_secondary,
            anchor="w",
            wraplength=310,
        )
        self.calibration_status_label.grid(row=2, column=0, columnspan=2, sticky="ew", padx=12, pady=(0, 10))

        self.pause_btn = ctk.CTkButton(
            card,
            text="Pause 15m",
            height=34,
            corner_radius=8,
            fg_color=PALETTE.bg_elevated,
            hover_color=PALETTE.border_subtle,
            text_color=PALETTE.text_primary,
            font=FONT_SMALL,
            command=self._handle_pause_click,
        )
        self.pause_btn.grid(row=3, column=0, sticky="ew", padx=(12, 6), pady=(0, 10))

        self.reset_btn = ctk.CTkButton(
            card,
            text="Reset Defaults",
            height=34,
            corner_radius=8,
            fg_color=PALETTE.bg_elevated,
            hover_color=PALETTE.border_subtle,
            text_color=PALETTE.text_secondary,
            font=FONT_SMALL,
            command=self._handle_reset_click,
        )
        self.reset_btn.grid(row=3, column=1, sticky="ew", padx=(6, 12), pady=(0, 10))

        cam_row = ctk.CTkFrame(card, fg_color="transparent")
        cam_row.grid(row=4, column=0, columnspan=2, sticky="ew", padx=12, pady=(0, 8))
        cam_row.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            cam_row, text="Webcam Device", font=FONT_SMALL, text_color=PALETTE.text_secondary
        ).grid(row=0, column=0, sticky="w", padx=(0, 10))

        self.camera_var = ctk.StringVar(value=f"Camera {self.config.camera.device_index}")
        self.camera_combo = ctk.CTkComboBox(
            cam_row,
            values=[f"Camera {i}" for i in range(4)],
            variable=self.camera_var,
            state="readonly",
            height=30,
            font=FONT_SMALL,
            command=self._handle_camera_selected,
        )
        self.camera_combo.grid(row=0, column=1, sticky="ew")

        self.writing_mode_var = ctk.BooleanVar(value=self.config.thresholds.writing_mode)
        self.writing_mode_switch = ctk.CTkSwitch(
            card,
            text="Writing / Note-Taking Mode",
            variable=self.writing_mode_var,
            font=FONT_SMALL,
            text_color=PALETTE.text_primary,
            progress_color=PALETTE.accent_cyan,
            command=self._on_writing_mode_toggled,
        )
        self.writing_mode_switch.grid(row=5, column=0, columnspan=2, sticky="w", padx=12, pady=(2, 2))

        ctk.CTkLabel(
            card,
            text="Dampens shoulder alerts while writing or mousing; keeps head tilt & slouch active.",
            font=FONT_TINY,
            text_color=PALETTE.text_muted,
            wraplength=310,
            justify="left",
            anchor="w",
        ).grid(row=6, column=0, columnspan=2, sticky="ew", padx=12, pady=(0, 10))

    def _add_slider_row(
        self,
        parent: ctk.CTkFrame,
        row: int,
        title: str,
        from_: float,
        to: float,
        steps: int,
        initial: float,
        formatter: Callable[[float], str],
        on_change: Callable[[float], None],
    ) -> tuple[ctk.CTkSlider, ctk.CTkLabel]:
        header = ctk.CTkFrame(parent, fg_color="transparent")
        header.grid(row=row * 2, column=0, sticky="ew", padx=12, pady=(8, 2))
        header.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(header, text=title, font=FONT_SMALL, text_color=PALETTE.text_primary).grid(
            row=0, column=0, sticky="w"
        )
        val_label = ctk.CTkLabel(
            header, text=formatter(initial), font=FONT_SMALL, text_color=PALETTE.accent_cyan
        )
        val_label.grid(row=0, column=1, sticky="e")

        def _handle(val: float) -> None:
            val_label.configure(text=formatter(val))
            on_change(float(val))
            self._emit_config_changed()

        slider = ctk.CTkSlider(
            parent,
            from_=from_,
            to=to,
            number_of_steps=steps,
            progress_color=PALETTE.accent_blue,
            button_color=PALETTE.text_primary,
            button_hover_color=PALETTE.accent_cyan,
            command=_handle,
        )
        slider.set(initial)
        slider.grid(row=row * 2 + 1, column=0, sticky="ew", padx=12, pady=(0, 4))
        return slider, val_label

    def _build_sensitivity_card(self, row: int) -> None:
        card = ctk.CTkFrame(
            self.right_panel,
            fg_color=PALETTE.bg_card,
            border_color=PALETTE.border_subtle,
            border_width=1,
            corner_radius=12,
        )
        card.grid(row=row, column=0, sticky="ew", padx=8, pady=(0, 12))
        card.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            card, text="Detection Sensitivity", font=FONT_SECTION, text_color=PALETTE.text_primary
        ).grid(row=0, column=0, sticky="w", padx=12, pady=(10, 4))

        inner = ctk.CTkFrame(card, fg_color="transparent")
        inner.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        inner.grid_columnconfigure(0, weight=1)

        self.tilt_slider, self.tilt_val_label = self._add_slider_row(
            inner,
            0,
            "Head Tilt Threshold",
            8.0,
            25.0,
            17,
            self.config.thresholds.head_tilt_deg,
            lambda v: f"{v:.0f}°",
            lambda v: setattr(self.config.thresholds, "head_tilt_deg", round(v, 1)),
        )
        self.slouch_slider, self.slouch_val_label = self._add_slider_row(
            inner,
            1,
            "Slouch Threshold (lower = stricter)",
            6.0,
            35.0,
            29,
            self.config.thresholds.slouch_sensitivity * 100.0,
            lambda v: f"{v:.0f}%",
            lambda v: setattr(self.config.thresholds, "slouch_sensitivity", round(v / 100.0, 3)),
        )
        self.delay_slider, self.delay_val_label = self._add_slider_row(
            inner,
            2,
            "Head/Neck Grace Delay",
            2.0,
            15.0,
            13,
            self.config.thresholds.grace_period_sec,
            lambda v: f"{v:.0f}s",
            lambda v: setattr(self.config.thresholds, "grace_period_sec", round(v, 1)),
        )
        self.shoulder_slider, self.shoulder_val_label = self._add_slider_row(
            inner,
            3,
            "Shoulder Imbalance Limit",
            5.0,
            30.0,
            25,
            self.config.thresholds.shoulder_imbalance_threshold * 100.0,
            lambda v: f"{v:.0f}%",
            lambda v: setattr(
                self.config.thresholds, "shoulder_imbalance_threshold", round(v / 100.0, 3)
            ),
        )
        self.shoulder_delay_slider, self.shoulder_delay_val_label = self._add_slider_row(
            inner,
            4,
            "Shoulder Grace Delay",
            3.0,
            25.0,
            22,
            self.config.thresholds.shoulder_grace_period_sec,
            lambda v: f"{v:.0f}s",
            lambda v: setattr(self.config.thresholds, "shoulder_grace_period_sec", round(v, 1)),
        )

        self.dampen_motion_var = ctk.BooleanVar(value=self.config.thresholds.shoulder_motion_dampening)
        ctk.CTkSwitch(
            inner,
            text="Auto-Dampen Writing/Mouse Motion",
            variable=self.dampen_motion_var,
            font=FONT_SMALL,
            text_color=PALETTE.text_primary,
            progress_color=PALETTE.accent_blue,
            command=self._on_dampen_motion_toggled,
        ).grid(row=10, column=0, sticky="w", padx=12, pady=(6, 2))

    def _build_alerts_card(self, row: int) -> None:
        card = ctk.CTkFrame(
            self.right_panel,
            fg_color=PALETTE.bg_card,
            border_color=PALETTE.border_subtle,
            border_width=1,
            corner_radius=12,
        )
        card.grid(row=row, column=0, sticky="ew", padx=8, pady=(0, 12))
        card.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            card, text="Alert Modes", font=FONT_SECTION, text_color=PALETTE.text_primary
        ).grid(row=0, column=0, sticky="w", padx=12, pady=(10, 6))

        self.audio_var = ctk.BooleanVar(value=self.config.alerts.audio_enabled)
        self.toast_var = ctk.BooleanVar(value=self.config.alerts.toast_enabled)
        self.pill_var = ctk.BooleanVar(value=self.config.alerts.pill_enabled)
        self.glow_var = ctk.BooleanVar(value=self.config.alerts.edge_glow_enabled)

        toggles = [
            ("Audio Alerts (Voice / Chime)", self.audio_var, "audio_enabled"),
            ("Windows Toast Notification", self.toast_var, "toast_enabled"),
            ("Floating Top Warning Pill", self.pill_var, "pill_enabled"),
            ("Screen-Edge Glow Indicator", self.glow_var, "edge_glow_enabled"),
        ]
        for idx, (label, var, attr) in enumerate(toggles, start=1):
            sw = ctk.CTkSwitch(
                card,
                text=label,
                variable=var,
                font=FONT_SMALL,
                text_color=PALETTE.text_primary,
                progress_color=PALETTE.accent_blue,
                command=lambda a=attr, v=var: self._on_alert_toggle(a, bool(v.get())),
            )
            sw.grid(row=idx, column=0, sticky="w", padx=12, pady=4)

        voice_row = ctk.CTkFrame(card, fg_color="transparent")
        voice_row.grid(row=len(toggles) + 1, column=0, sticky="ew", padx=12, pady=(6, 4))
        voice_row.grid_columnconfigure((0, 1), weight=1)

        self._audio_mode_labels = {
            "voice_and_chime": "Voice + Chime",
            "voice_only": "Voice Only",
            "chime_only": "Chime Only",
        }
        self._label_to_audio_mode = {v: k for k, v in self._audio_mode_labels.items()}
        self.audio_mode_var = ctk.StringVar(
            value=self._audio_mode_labels.get(self.config.alerts.audio_mode, "Voice + Chime")
        )
        self.audio_mode_combo = ctk.CTkComboBox(
            voice_row,
            values=list(self._audio_mode_labels.values()),
            variable=self.audio_mode_var,
            state="readonly",
            height=28,
            font=FONT_SMALL,
            command=self._on_audio_mode_selected,
        )
        self.audio_mode_combo.grid(row=0, column=0, sticky="ew", padx=(0, 6))

        self._lang_labels = {"te": "Telugu (తెలుగు)", "en": "English"}
        self._label_to_lang = {v: k for k, v in self._lang_labels.items()}
        self.voice_lang_var = ctk.StringVar(
            value=self._lang_labels.get(self.config.alerts.voice_language, "Telugu (తెలుగు)")
        )
        self.voice_lang_combo = ctk.CTkComboBox(
            voice_row,
            values=list(self._lang_labels.values()),
            variable=self.voice_lang_var,
            state="readonly",
            height=28,
            font=FONT_SMALL,
            command=self._on_voice_lang_selected,
        )
        self.voice_lang_combo.grid(row=0, column=1, sticky="ew", padx=(6, 6))

        self.test_voice_btn = ctk.CTkButton(
            voice_row,
            text="Test",
            width=56,
            height=28,
            font=FONT_SMALL,
            fg_color=PALETTE.bg_elevated,
            hover_color=PALETTE.border_subtle,
            command=self._handle_test_voice,
        )
        self.test_voice_btn.grid(row=0, column=2, sticky="e")

        vol_frame = ctk.CTkFrame(card, fg_color="transparent")
        vol_frame.grid(row=len(toggles) + 2, column=0, sticky="ew", pady=(2, 4))
        vol_frame.grid_columnconfigure(0, weight=1)
        self.volume_slider, self.volume_val_label = self._add_slider_row(
            vol_frame,
            0,
            "Alert Volume",
            0.0,
            100.0,
            20,
            self.config.alerts.audio_volume * 100.0,
            lambda v: f"{v:.0f}%",
            lambda v: setattr(self.config.alerts, "audio_volume", round(v / 100.0, 2)),
        )

        self.break_var = ctk.BooleanVar(value=self.config.alerts.break_reminder_enabled)
        ctk.CTkSwitch(
            card,
            text="Study Break & Stretch Reminder",
            variable=self.break_var,
            font=FONT_SMALL,
            text_color=PALETTE.text_primary,
            progress_color=PALETTE.accent_cyan,
            command=lambda: self._on_alert_toggle("break_reminder_enabled", bool(self.break_var.get())),
        ).grid(row=len(toggles) + 3, column=0, sticky="w", padx=12, pady=(4, 2))

        break_frame = ctk.CTkFrame(card, fg_color="transparent")
        break_frame.grid(row=len(toggles) + 4, column=0, sticky="ew", pady=(0, 10))
        break_frame.grid_columnconfigure(0, weight=1)
        self.break_slider, self.break_val_label = self._add_slider_row(
            break_frame,
            0,
            "Break Interval",
            15.0,
            120.0,
            21,
            float(self.config.alerts.break_interval_min),
            lambda v: f"{v:.0f}m",
            lambda v: setattr(self.config.alerts, "break_interval_min", int(round(v))),
        )

    def _build_system_card(self, row: int) -> None:
        card = ctk.CTkFrame(
            self.right_panel,
            fg_color=PALETTE.bg_card,
            border_color=PALETTE.border_subtle,
            border_width=1,
            corner_radius=12,
        )
        card.grid(row=row, column=0, sticky="ew", padx=8, pady=(0, 12))
        card.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            card, text="System Preferences", font=FONT_SECTION, text_color=PALETTE.text_primary
        ).grid(row=0, column=0, sticky="w", padx=12, pady=(10, 6))

        self.tray_close_var = ctk.BooleanVar(value=self.config.minimize_to_tray)
        ctk.CTkSwitch(
            card,
            text="Close / Minimize to System Tray",
            variable=self.tray_close_var,
            font=FONT_SMALL,
            text_color=PALETTE.text_primary,
            progress_color=PALETTE.accent_blue,
            command=self._on_tray_close_toggled,
        ).grid(row=1, column=0, sticky="w", padx=12, pady=4)

        self.startup_var = ctk.BooleanVar(value=self.config.launch_on_startup)
        ctk.CTkSwitch(
            card,
            text="Launch on Windows Startup",
            variable=self.startup_var,
            font=FONT_SMALL,
            text_color=PALETTE.text_primary,
            progress_color=PALETTE.accent_blue,
            command=self._on_startup_toggled,
        ).grid(row=2, column=0, sticky="w", padx=12, pady=(4, 12))

    def set_startup_callback(self, callback: Callable[[bool], bool]) -> None:
        self._startup_toggle_cb = callback

    def set_writing_mode_callback(self, callback: Callable[[bool], None]) -> None:
        self._writing_mode_cb = callback

    def set_test_voice_callback(self, callback: Callable[[], None]) -> None:
        self._test_voice_cb = callback

    def _handle_test_voice(self) -> None:
        if self._test_voice_cb is not None:
            self._test_voice_cb()

    def _on_audio_mode_selected(self, choice: str) -> None:
        mode = self._label_to_audio_mode.get(choice, "voice_and_chime")
        self.config.alerts.audio_mode = mode
        self._emit_config_changed()

    def _on_voice_lang_selected(self, choice: str) -> None:
        lang = self._label_to_lang.get(choice, "te")
        self.config.alerts.voice_language = lang
        self._emit_config_changed()

    def set_voice_language_ui(self, language: str) -> None:
        lang = language if language in self._lang_labels else "te"
        self.config.alerts.voice_language = lang
        self.voice_lang_var.set(self._lang_labels[lang])

    def set_writing_mode_ui(self, enabled: bool) -> None:
        """Update Writing Mode switch and header badge cleanly."""
        self.config.thresholds.writing_mode = bool(enabled)
        self.writing_mode_var.set(bool(enabled))
        if enabled:
            self.writing_badge.configure(
                text="Writing Mode Active",
                text_color=PALETTE.accent_cyan,
                fg_color="#0E2938",
            )
        else:
            self.writing_badge.configure(
                text="Writing Mode Off",
                text_color=PALETTE.text_muted,
                fg_color=PALETTE.paused_bg,
            )

    def _on_writing_mode_toggled(self) -> None:
        enabled = bool(self.writing_mode_var.get())
        self.set_writing_mode_ui(enabled)
        if self._writing_mode_cb is not None:
            self._writing_mode_cb(enabled)
        self._emit_config_changed()

    def _on_dampen_motion_toggled(self) -> None:
        self.config.thresholds.shoulder_motion_dampening = bool(self.dampen_motion_var.get())
        self._emit_config_changed()

    def _on_tray_close_toggled(self) -> None:
        self.config.minimize_to_tray = bool(self.tray_close_var.get())
        self._emit_config_changed()

    def _on_startup_toggled(self) -> None:
        desired = bool(self.startup_var.get())
        if self._startup_toggle_cb is not None:
            ok = self._startup_toggle_cb(desired)
            if not ok:
                self.startup_var.set(not desired)
                return
        self.config.launch_on_startup = desired
        self._emit_config_changed()

    def _on_alert_toggle(self, attr: str, value: bool) -> None:
        setattr(self.config.alerts, attr, value)
        self._emit_config_changed()

    def set_config_changed_callback(self, callback: Callable[[AppConfig], None]) -> None:
        self._config_changed_cb = callback

    def set_action_callbacks(
        self,
        *,
        on_calibrate: Optional[Callable[[], None]] = None,
        on_toggle_pause: Optional[Callable[[], None]] = None,
        on_reset: Optional[Callable[[], None]] = None,
        on_camera_change: Optional[Callable[[int], None]] = None,
    ) -> None:
        self._calibrate_cb = on_calibrate
        self._toggle_pause_cb = on_toggle_pause
        self._reset_cb = on_reset
        self._camera_change_cb = on_camera_change

    def set_quit_callback(self, callback: Callable[[], None]) -> None:
        self._quit_cb = callback

    def set_history_callbacks(
        self,
        *,
        on_refresh: Optional[Callable[[], None]] = None,
        on_clear: Optional[Callable[[], None]] = None,
        on_export_csv: Optional[Callable[[], str]] = None,
    ) -> None:
        self._refresh_history_cb = on_refresh
        self._clear_history_cb = on_clear
        self._export_csv_cb = on_export_csv

    def _on_tab_changed(self) -> None:
        if self.left_tabs.get() == "Session History":
            self._handle_refresh_history()

    def _handle_refresh_history(self) -> None:
        if self._refresh_history_cb is not None:
            self._refresh_history_cb()

    def _handle_clear_history(self) -> None:
        if self._clear_history_cb is not None:
            self._clear_history_cb()

    def _handle_export_csv(self) -> None:
        if self._export_csv_cb is not None:
            msg = self._export_csv_cb()
            if msg:
                self.agg_summary_label.configure(text=msg, text_color=PALETTE.good)

    @property
    def is_live_tab_active(self) -> bool:
        try:
            return self.left_tabs.get() == "Live Monitor"
        except Exception:
            return True

    def update_session_summary(
        self,
        summary: SessionSummary,
        break_remaining_sec: Optional[float] = None,
    ) -> None:
        """Update the live current-session analytics strip."""
        total_sec = int(summary.active_seconds)
        mins, secs = divmod(total_sec, 60)
        hours, mins = divmod(mins, 60)
        dur_str = f"{hours:d}:{mins:02d}:{secs:02d}" if hours else f"{mins:02d}:{secs:02d}"
        self.sess_duration_lbl.configure(text=dur_str)

        pct = summary.good_posture_pct
        score_color = PALETTE.good if pct >= 80.0 else (PALETTE.warning if pct >= 60.0 else PALETTE.alert)
        self.sess_score_lbl.configure(text=f"{pct:.0f}%", text_color=score_color)
        self.sess_alerts_lbl.configure(text=str(summary.alert_count))
        self.sess_issue_lbl.configure(text=(summary.top_issue or "None")[:18])
        if not self.config.alerts.break_reminder_enabled or break_remaining_sec is None:
            self.sess_break_lbl.configure(text="Off")
        else:
            rem_min = max(1, int((break_remaining_sec + 59.0) // 60.0))
            self.sess_break_lbl.configure(text=f"{rem_min}m")

    def update_history_panel(self, aggregate: AggregateStats, sessions: list[SessionRecord]) -> None:
        """Render aggregate posture statistics and recent sessions into the History tab."""
        total_mins = int(round(aggregate.total_active_seconds / 60.0))
        self.agg_summary_label.configure(
            text=(
                f"All-time: {aggregate.total_sessions} sessions · "
                f"{total_mins} min · {aggregate.overall_good_pct:.0f}% good · "
                f"{aggregate.total_alerts} alerts · Top: {aggregate.most_common_issue}"
            )
        )
        for child in self.history_list_frame.winfo_children():
            child.destroy()

        if not sessions:
            ctk.CTkLabel(
                self.history_list_frame,
                text="No completed study sessions recorded yet.",
                font=FONT_BODY,
                text_color=PALETTE.text_muted,
            ).grid(row=0, column=0, padx=12, pady=24)
            return

        for idx, rec in enumerate(sessions):
            row_card = ctk.CTkFrame(
                self.history_list_frame,
                fg_color=PALETTE.bg_elevated,
                corner_radius=10,
            )
            row_card.grid(row=idx, column=0, sticky="ew", padx=6, pady=4)
            row_card.grid_columnconfigure(0, weight=1)

            mins = max(0.0, rec.active_seconds / 60.0)
            date_str = rec.started_at.replace("T", " ").replace("+00:00", " UTC")
            issue_str = rec.top_issue or "No alerts"
            line = (
                f"{date_str}  |  {mins:.1f} min  |  "
                f"{rec.good_posture_pct:.0f}% good  |  {rec.alert_count} alerts ({issue_str})"
            )
            ctk.CTkLabel(
                row_card,
                text=line,
                font=FONT_SMALL,
                text_color=PALETTE.text_primary,
                anchor="w",
            ).grid(row=0, column=0, sticky="ew", padx=12, pady=8)

    @property
    def is_window_visible(self) -> bool:
        try:
            return (not self._is_hidden_to_tray) and (self.state() == "normal")
        except Exception:
            return not self._is_hidden_to_tray

    def _apply_window_icon(self) -> None:
        ico_path = get_resource_root() / "assets" / "axisguard.ico"
        if ico_path.is_file() and not ico_path.is_symlink():
            try:
                self.iconbitmap(str(ico_path))
            except Exception:
                pass

    def _on_window_close_requested(self) -> None:
        if self.config.minimize_to_tray and not self._quitting:
            self.hide_to_tray()
        else:
            self.request_quit()

    def _on_window_unmap(self, event: object) -> None:
        if getattr(event, "widget", None) is not self:
            return
        if self.config.minimize_to_tray and not self._quitting:
            try:
                if self.state() == "iconic":
                    self.after_idle(self.hide_to_tray)
            except Exception:
                pass

    def hide_to_tray(self) -> None:
        """Hide dashboard window to the Windows System Tray while keeping monitoring active."""
        self._is_hidden_to_tray = True
        self.clear_preview("Minimized to System Tray")
        self.withdraw()

    def show_from_tray(self) -> None:
        """Restore and raise dashboard window from the System Tray."""
        self._is_hidden_to_tray = False
        self.deiconify()
        try:
            self.state("normal")
        except Exception:
            pass
        self.lift()
        try:
            self.focus_force()
        except Exception:
            pass

    def request_quit(self) -> None:
        """Perform full application shutdown rather than hiding to tray."""
        self._quitting = True
        if self._quit_cb is not None:
            self._quit_cb()
        else:
            self.destroy()

    def _handle_calibrate_click(self) -> None:
        if self._calibrate_cb is not None:
            self._calibrate_cb()

    def _handle_pause_click(self) -> None:
        if self._toggle_pause_cb is not None:
            self._toggle_pause_cb()

    def _handle_reset_click(self) -> None:
        self.config = self.config_manager.reset_defaults(preserve_baseline=True)
        self.sync_controls_from_config()
        if self._reset_cb is not None:
            self._reset_cb()

    def _handle_camera_selected(self, choice: str) -> None:
        try:
            idx = int(choice.replace("Camera", "").strip())
        except ValueError:
            idx = 0
        self.config.camera.device_index = idx
        self._emit_config_changed()
        if self._camera_change_cb is not None:
            self._camera_change_cb(idx)

    def update_camera_choices(self, indices: list[int]) -> None:
        """Update available camera options safely on the UI thread."""
        values = [f"Camera {i}" for i in (indices or [0])]
        current = f"Camera {self.config.camera.device_index}"
        if current not in values:
            values.append(current)
        self.camera_combo.configure(values=values)
        self.camera_var.set(current)

    def update_calibration_progress(self, progress: CalibrationProgress, drift_suggested: bool = False) -> None:
        """Refresh calibration progress bar, button state, and drift recommendation."""
        if progress.state == CalibrationState.COUNTDOWN:
            self.calibrate_btn.configure(text=f"Calibrating ({max(1, int(progress.remaining_sec + 0.99))}s)...", state="disabled")
            self.cal_progress.set(progress.progress_ratio)
            self.calibration_status_label.configure(text=progress.message, text_color=PALETTE.accent_cyan)
            return

        self.calibrate_btn.configure(text="Calibrate Good Posture", state="normal")
        if progress.state == CalibrationState.FAILED:
            self.cal_progress.set(0.0)
            self.calibration_status_label.configure(text=progress.message, text_color=PALETTE.alert)
        elif drift_suggested:
            self.cal_progress.set(1.0)
            self.calibration_status_label.configure(
                text="Screen or chair height shifted — consider re-calibrating",
                text_color=PALETTE.warning,
            )
        elif self.config.baseline.calibrated or progress.state == CalibrationState.COMPLETED:
            self.cal_progress.set(1.0)
            self.calibration_status_label.configure(
                text="Personal baseline calibrated",
                text_color=PALETTE.good,
            )

    def set_paused_ui(self, is_paused: bool, remaining_sec: Optional[float] = None) -> None:
        self._is_paused_ui = is_paused
        if is_paused:
            if remaining_sec is not None:
                mins = max(1, int(round(remaining_sec / 60.0)))
                self.pause_btn.configure(text=f"Resume ({mins}m left)", fg_color=PALETTE.accent_blue)
            else:
                self.pause_btn.configure(text="Resume", fg_color=PALETTE.accent_blue)
        else:
            self.pause_btn.configure(text="Pause 15m", fg_color=PALETTE.bg_elevated)

    def _emit_config_changed(self) -> None:
        if self._config_changed_cb is not None:
            self._config_changed_cb(self.config)

    def sync_controls_from_config(self) -> None:
        """Synchronize sliders and alert switches to match ``self.config``."""
        t = self.config.thresholds
        a = self.config.alerts
        self.tilt_slider.set(t.head_tilt_deg)
        self.tilt_val_label.configure(text=f"{t.head_tilt_deg:.0f}°")
        self.slouch_slider.set(t.slouch_sensitivity * 100.0)
        self.slouch_val_label.configure(text=f"{t.slouch_sensitivity * 100.0:.0f}%")
        self.shoulder_slider.set(t.shoulder_imbalance_threshold * 100.0)
        self.shoulder_val_label.configure(text=f"{t.shoulder_imbalance_threshold * 100.0:.0f}%")
        self.delay_slider.set(t.grace_period_sec)
        self.delay_val_label.configure(text=f"{t.grace_period_sec:.0f}s")
        self.shoulder_delay_slider.set(t.shoulder_grace_period_sec)
        self.shoulder_delay_val_label.configure(text=f"{t.shoulder_grace_period_sec:.0f}s")
        self.dampen_motion_var.set(t.shoulder_motion_dampening)
        self.set_writing_mode_ui(t.writing_mode)
        self.audio_var.set(a.audio_enabled)
        self.audio_mode_var.set(self._audio_mode_labels.get(a.audio_mode, "Voice + Chime"))
        self.set_voice_language_ui(a.voice_language)
        self.break_var.set(a.break_reminder_enabled)
        self.break_slider.set(float(a.break_interval_min))
        self.break_val_label.configure(text=f"{a.break_interval_min}m")
        self.toast_var.set(a.toast_enabled)
        self.pill_var.set(a.pill_enabled)
        self.glow_var.set(a.edge_glow_enabled)
        self.volume_slider.set(a.audio_volume * 100.0)
        self.volume_val_label.configure(text=f"{a.audio_volume * 100.0:.0f}%")
        self.preview_var.set(self.config.camera.preview_enabled)
        self.camera_var.set(f"Camera {self.config.camera.device_index}")
        self.tray_close_var.set(self.config.minimize_to_tray)
        self.startup_var.set(self.config.launch_on_startup)

    def set_status(
        self,
        state: AlertState,
        issue: str = "",
        *,
        writing_mode: bool = False,
        shoulder_dampened: bool = False,
    ) -> None:
        """Update the live posture status badge color and label."""
        base_text, fg_color, bg_color = STATUS_STYLES.get(
            state, ("Active", PALETTE.text_primary, PALETTE.paused_bg)
        )
        display = (
            f"●  {issue}"
            if issue and state in (AlertState.GRACE_PERIOD, AlertState.ALERTING)
            else f"●  {base_text}"
        )
        self.status_badge.configure(text=display, text_color=fg_color, fg_color=bg_color)
        if issue:
            hint_text = f"Detected: {issue}"
            hint_color = fg_color
        elif writing_mode:
            hint_text = "Status: Writing Mode Active (shoulders dampened)"
            hint_color = PALETTE.accent_cyan
        elif shoulder_dampened:
            hint_text = "Status: Good Posture (writing/mouse motion dampened)"
            hint_color = PALETTE.good
        else:
            hint_text = f"Status: {base_text}"
            hint_color = PALETTE.text_secondary
        self.issue_hint_label.configure(text=hint_text, text_color=hint_color)

    def set_preview_toggle_callback(self, callback: Callable[[bool], None]) -> None:
        self._preview_toggle_cb = callback

    def _on_preview_toggled(self) -> None:
        enabled = bool(self.preview_var.get())
        self.config.camera.preview_enabled = enabled
        if not enabled:
            self.clear_preview("Live preview paused — background posture tracking active")
        if self._preview_toggle_cb is not None:
            self._preview_toggle_cb(enabled)

    def clear_preview(self, message: str = "Camera preview hidden") -> None:
        """Clear preview image and display a lightweight status placeholder."""
        self._current_ctk_image = None
        self.preview_label.configure(image=None, text=message)

    def update_preview_image(self, pil_image: Image.Image) -> None:
        """Render a PIL RGB preview image inside the preview frame."""
        if not self.preview_var.get():
            return
        max_w = max(320, self.preview_placeholder.winfo_width() - 24)
        max_h = max(240, self.preview_placeholder.winfo_height() - 24)
        aspect = pil_image.width / max(1, pil_image.height)
        disp_w = min(max_w, int(max_h * aspect))
        disp_h = max(180, int(disp_w / max(0.1, aspect)))
        ctk_img = ctk.CTkImage(light_image=pil_image, dark_image=pil_image, size=(disp_w, disp_h))
        self._current_ctk_image = ctk_img
        self.preview_label.configure(image=ctk_img, text="")

    def update_metric_cards(
        self,
        roll_deg: float,
        slouch_score: float,
        shoulder_delta: float,
        fps: float = 0.0,
        *,
        writing_mode: bool = False,
        shoulder_sustained: bool = False,
    ) -> None:
        """Refresh the live roll, forward slouch, and shoulder balance numeric cards."""
        t = self.config.thresholds
        effective_slouch = t.slouch_sensitivity + (t.writing_mode_slouch_relax if writing_mode else 0.0)
        roll_color = PALETTE.alert if abs(roll_deg) > t.head_tilt_deg else PALETTE.text_primary
        slouch_color = PALETTE.alert if slouch_score > effective_slouch else PALETTE.text_primary
        if writing_mode:
            shoulder_color = PALETTE.text_muted
        elif shoulder_sustained:
            shoulder_color = PALETTE.alert
        elif shoulder_delta > t.shoulder_imbalance_threshold:
            shoulder_color = PALETTE.warning
        else:
            shoulder_color = PALETTE.text_primary
        self.roll_value_label.configure(text=f"{roll_deg:+.1f}°", text_color=roll_color)
        self.slouch_value_label.configure(
            text=f"{int(round(slouch_score * 100))}%", text_color=slouch_color
        )
        self.shoulder_value_label.configure(
            text=f"{int(round(shoulder_delta * 100))}%", text_color=shoulder_color
        )
        if fps > 0.0:
            self.fps_badge.configure(text=f"640×480 · {fps:.1f} FPS")
        else:
            self.fps_badge.configure(text="640×480 · Standby")
