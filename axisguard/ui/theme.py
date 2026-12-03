"""Color tokens and typography helpers for AxisGuard's distraction-free dark UI."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ThemePalette:
    bg_root: str = "#0B0E14"
    bg_surface: str = "#131822"
    bg_card: str = "#181E2B"
    bg_elevated: str = "#202737"
    border_subtle: str = "#283246"

    text_primary: str = "#F1F5F9"
    text_secondary: str = "#94A3B8"
    text_muted: str = "#64748B"

    accent_blue: str = "#3B82F6"
    accent_blue_hover: str = "#2563EB"
    accent_cyan: str = "#06B6D4"

    good: str = "#10B981"
    good_bg: str = "#0D2B24"
    warning: str = "#F59E0B"
    warning_bg: str = "#2D210B"
    alert: str = "#EF4444"
    alert_bg: str = "#2E1216"
    paused: str = "#64748B"
    paused_bg: str = "#1E2430"


PALETTE = ThemePalette()

FONT_TITLE = ("Segoe UI", 21, "bold")
FONT_SUBTITLE = ("Segoe UI", 12)
FONT_SECTION = ("Segoe UI", 13, "bold")
FONT_BODY = ("Segoe UI", 12)
FONT_SMALL = ("Segoe UI", 11)
FONT_TINY = ("Segoe UI", 10)
FONT_METRIC = ("Segoe UI", 20, "bold")
FONT_BADGE = ("Segoe UI", 13, "bold")
