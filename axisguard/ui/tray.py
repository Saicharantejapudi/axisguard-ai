"""System tray icon controller with dynamic posture status colors."""

from __future__ import annotations

import threading
from typing import Optional

from PIL import Image, ImageDraw
import pystray

from axisguard.alerts.engine import AlertState
from axisguard.logger import get_logger

_log = get_logger("ui.tray")

_STATE_RGB: dict[AlertState, tuple[int, int, int]] = {
    AlertState.GOOD: (16, 185, 129),        # Green
    AlertState.GRACE_PERIOD: (245, 158, 11),  # Yellow / Amber
    AlertState.ALERTING: (239, 68, 68),     # Red
    AlertState.PAUSED: (100, 116, 139),     # Gray
    AlertState.NO_SUBJECT: (100, 116, 139), # Gray
}

_STATE_TITLES: dict[AlertState, str] = {
    AlertState.GOOD: "AxisGuard — Good Posture",
    AlertState.GRACE_PERIOD: "AxisGuard — Adjusting",
    AlertState.ALERTING: "AxisGuard — Posture Alert",
    AlertState.PAUSED: "AxisGuard — Paused",
    AlertState.NO_SUBJECT: "AxisGuard — Waiting for Face",
}


def create_tray_icon_image(state: AlertState, size: int = 64) -> Image.Image:
    """Render a crisp AxisGuard shield-axis tray icon colored by posture state."""
    accent = _STATE_RGB.get(state, (100, 116, 139))
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    pad = max(2, size // 16)
    draw.ellipse((pad, pad, size - pad, size - pad), fill=(15, 20, 30, 255), outline=accent, width=max(3, size // 10))

    # Central vertical posture spine + horizontal shoulder crossbar ("Axis" glyph)
    cx = size // 2
    cy = size // 2
    top_y = int(size * 0.25)
    bot_y = int(size * 0.76)
    bar_w = max(2, size // 14)

    draw.ellipse((cx - bar_w * 2, top_y - bar_w, cx + bar_w * 2, top_y + bar_w * 3), fill=accent)
    draw.line((cx, top_y + bar_w * 2, cx, bot_y), fill=(241, 245, 249, 255), width=bar_w)
    draw.line((int(size * 0.30), cy + 2, int(size * 0.70), cy + 2), fill=accent, width=bar_w)
    return img


class SystemTrayController:
    """Manages the Windows system tray icon and dynamic status color updates."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._state = AlertState.PAUSED
        self._last_title = _STATE_TITLES[AlertState.PAUSED]
        self._icon: Optional[pystray.Icon] = None
        self._started = False
        self._cached_icons: dict[AlertState, Image.Image] = {
            st: create_tray_icon_image(st, 64) for st in AlertState
        }

    def start(self) -> None:
        """Start the system tray icon asynchronously."""
        with self._lock:
            if self._started:
                return
            try:
                self._icon = pystray.Icon(
                    name="AxisGuard",
                    icon=self._cached_icons[self._state],
                    title=self._last_title,
                )
                self._icon.run_detached()
                self._started = True
                _log.info("Started system tray icon")
            except Exception as exc:
                _log.warning("Unable to initialize system tray icon: %s", exc)
                self._icon = None
                self._started = False

    def set_status(self, state: AlertState, issue: str = "") -> None:
        """Update tray icon color and hover tooltip only when state changes."""
        title = f"AxisGuard — {issue}" if issue and state in (AlertState.GRACE_PERIOD, AlertState.ALERTING) else _STATE_TITLES.get(state, "AxisGuard")
        with self._lock:
            if state == self._state and title == self._last_title:
                return
            self._state = state
            self._last_title = title
            if self._icon is not None and self._started:
                try:
                    self._icon.icon = self._cached_icons.get(state, self._cached_icons[AlertState.PAUSED])
                    self._icon.title = title[:120]
                except Exception:
                    pass

    def stop(self) -> None:
        """Stop and remove the tray icon cleanly."""
        with self._lock:
            if self._icon is not None:
                try:
                    self._icon.stop()
                except Exception:
                    pass
                self._icon = None
            self._started = False
