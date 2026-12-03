"""Dark-mode CustomTkinter main dashboard window for AxisGuard."""

from __future__ import annotations

from typing import Callable, Optional

import customtkinter as ctk
from PIL import Image

from axisguard import __app_name__, __version__
from axisguard.alerts.engine import AlertState
from axisguard.config import AppConfig, ConfigManager
from axisguard.ui.theme import (
    FONT_BADGE,
    FONT_BODY,
    FONT_METRIC,
    FONT_SECTION,
    FONT_SMALL,
    FONT_SUBTITLE,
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
        self._current_ctk_image: Optional[ctk.CTkImage] = None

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
        self.privacy_badge.pack(side="left", padx=(0, 10))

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
        self.left_panel.grid_rowconfigure(1, weight=1)

        top_bar = ctk.CTkFrame(self.left_panel, fg_color="transparent")
        top_bar.grid(row=0, column=0, sticky="ew", padx=16, pady=(14, 8))
        top_bar.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            top_bar,
            text="Live Monitor",
            font=FONT_SECTION,
            text_color=PALETTE.text_primary,
        ).grid(row=0, column=0, sticky="w")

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
        self.preview_switch.grid(row=0, column=1, sticky="e")

        self.preview_placeholder = ctk.CTkFrame(
            self.left_panel,
            fg_color=PALETTE.bg_card,
            border_color=PALETTE.border_subtle,
            border_width=1,
            corner_radius=12,
        )
        self.preview_placeholder.grid(row=1, column=0, sticky="nsew", padx=16, pady=(0, 12))
        self.preview_placeholder.grid_rowconfigure(0, weight=1)
        self.preview_placeholder.grid_columnconfigure(0, weight=1)

        self.preview_label = ctk.CTkLabel(
            self.preview_placeholder,
            text="Camera standby — waiting for worker",
            font=FONT_BODY,
            text_color=PALETTE.text_secondary,
        )
        self.preview_label.grid(row=0, column=0, sticky="nsew", padx=8, pady=8)

        metrics_row = ctk.CTkFrame(self.left_panel, fg_color="transparent")
        metrics_row.grid(row=2, column=0, sticky="ew", padx=16, pady=(0, 16))
        for col in range(3):
            metrics_row.grid_columnconfigure(col, weight=1)

        self.roll_value_label = self._create_metric_card(metrics_row, 0, "Head Roll", "0.0°")
        self.slouch_value_label = self._create_metric_card(metrics_row, 1, "Forward Slouch", "0%")
        self.shoulder_value_label = self._create_metric_card(metrics_row, 2, "Shoulder Offset", "0%")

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
        self.issue_hint_label.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 12))

    def set_status(self, state: AlertState, issue: str = "") -> None:
        """Update the live posture status badge color and label."""
        base_text, fg_color, bg_color = STATUS_STYLES.get(
            state, ("Active", PALETTE.text_primary, PALETTE.paused_bg)
        )
        display = f"●  {issue}" if issue and state in (AlertState.GRACE_PERIOD, AlertState.ALERTING) else f"●  {base_text}"
        self.status_badge.configure(text=display, text_color=fg_color, fg_color=bg_color)
        self.issue_hint_label.configure(
            text=f"Detected: {issue}" if issue else f"Status: {base_text}",
            text_color=fg_color if issue else PALETTE.text_secondary,
        )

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

    def update_metric_cards(self, roll_deg: float, slouch_score: float, shoulder_delta: float) -> None:
        """Refresh the live roll, forward slouch, and shoulder balance numeric cards."""
        self.roll_value_label.configure(text=f"{roll_deg:+.1f}°")
        self.slouch_value_label.configure(text=f"{int(round(slouch_score * 100))}%")
        self.shoulder_value_label.configure(text=f"{int(round(shoulder_delta * 100))}%")
