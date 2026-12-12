"""System tray icon controller with dynamic status colors and right-click menu."""

from __future__ import annotations

import queue
import threading
from typing import Any, Callable, Optional

from PIL import Image, ImageDraw
import pystray

from axisguard.alerts.engine import AlertState
from axisguard.logger import get_logger

_log = get_logger("ui.tray")

_STATE_RGB: dict[AlertState, tuple[int, int, int]] = {
    AlertState.GOOD: (16, 185, 129),
    AlertState.GRACE_PERIOD: (245, 158, 11),
    AlertState.ALERTING: (239, 68, 68),
    AlertState.PAUSED: (100, 116, 139),
    AlertState.NO_SUBJECT: (100, 116, 139),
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
    draw.ellipse(
        (pad, pad, size - pad, size - pad),
        fill=(15, 20, 30, 255),
        outline=accent,
        width=max(3, size // 10),
    )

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
    """Manages the Windows system tray icon, menu actions, and status updates."""

    def __init__(self, on_action: Optional[Callable[[str, Any], None]] = None) -> None:
        self._lock = threading.Lock()
        self._state = AlertState.PAUSED
        self._is_paused = False
        self._writing_mode = False
        self._voice_language = "te"
        self._last_title = _STATE_TITLES[AlertState.PAUSED]
        self._icon: Optional[pystray.Icon] = None
        self._started = False
        self._on_action = on_action
        self._action_queue: queue.SimpleQueue[tuple[str, Any]] = queue.SimpleQueue()
        self._cached_icons: dict[AlertState, Image.Image] = {
            st: create_tray_icon_image(st, 64) for st in AlertState
        }

    def _enqueue(self, action: str, payload: Any = None) -> None:
        self._action_queue.put((action, payload))
        if self._on_action is not None:
            try:
                self._on_action(action, payload)
            except Exception as exc:
                _log.warning("Tray action callback error (%s): %s", action, exc)

    def drain_actions(self) -> list[tuple[str, Any]]:
        """Drain queued tray actions on the UI thread."""
        actions: list[tuple[str, Any]] = []
        while True:
            try:
                actions.append(self._action_queue.get_nowait())
            except queue.Empty:
                break
        return actions

    def build_menu(self) -> pystray.Menu:
        """Construct the pystray right-click menu."""
        return pystray.Menu(
            pystray.MenuItem(
                "Open Dashboard",
                lambda icon, item: self._enqueue("open_dashboard"),
                default=True,
            ),
            pystray.MenuItem(
                "Calibrate Good Posture",
                lambda icon, item: self._enqueue("calibrate"),
            ),
            pystray.MenuItem(
                "Writing / Note-Taking Mode",
                lambda icon, item: self._enqueue("toggle_writing_mode"),
                checked=lambda item: self._writing_mode,
            ),
            pystray.MenuItem(
                lambda item: (
                    "Voice: Telugu (Switch to English)"
                    if self._voice_language == "te"
                    else "Voice: English (Switch to Telugu)"
                ),
                lambda icon, item: self._enqueue("toggle_voice_lang"),
            ),
            pystray.MenuItem(
                "Reset Study Break Timer",
                lambda icon, item: self._enqueue("reset_break_timer"),
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                "Pause 15 mins",
                lambda icon, item: self._enqueue("pause", 15 * 60),
                enabled=lambda item: not self._is_paused,
            ),
            pystray.MenuItem(
                "Pause 30 mins",
                lambda icon, item: self._enqueue("pause", 30 * 60),
                enabled=lambda item: not self._is_paused,
            ),
            pystray.MenuItem(
                "Resume Monitoring",
                lambda icon, item: self._enqueue("resume"),
                enabled=lambda item: self._is_paused,
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                "Quit",
                lambda icon, item: self._enqueue("quit"),
            ),
        )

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
                    menu=self.build_menu(),
                )
                self._icon.run_detached()
                self._started = True
                _log.info("Started system tray icon with menu")
            except Exception as exc:
                _log.warning("Unable to initialize system tray icon: %s", exc)
                self._icon = None
                self._started = False

    def set_writing_mode(self, enabled: bool) -> None:
        """Synchronize the tray menu check state immediately."""
        self.set_status(self._state, writing_mode=bool(enabled), voice_language=self._voice_language)

    def set_voice_language(self, language: str) -> None:
        """Synchronize tray voice language indicator immediately."""
        lang = language if language in ("te", "en") else "te"
        self.set_status(self._state, writing_mode=self._writing_mode, voice_language=lang)

    def set_status(
        self,
        state: AlertState,
        issue: str = "",
        writing_mode: bool = False,
        voice_language: Optional[str] = None,
    ) -> None:
        """Update tray icon color, pause state, Writing Mode check, and hover tooltip."""
        paused_now = state == AlertState.PAUSED
        writing_now = bool(writing_mode)
        lang_now = voice_language if voice_language in ("te", "en") else self._voice_language
        base_title = (
            f"AxisGuard — {issue}"
            if issue and state in (AlertState.GRACE_PERIOD, AlertState.ALERTING)
            else _STATE_TITLES.get(state, "AxisGuard")
        )
        title = (
            base_title.replace("AxisGuard —", "AxisGuard [Writing Mode] —", 1)
            if writing_now and "AxisGuard —" in base_title
            else base_title
        )
        with self._lock:
            menu_changed = (
                (paused_now != self._is_paused)
                or (writing_now != self._writing_mode)
                or (lang_now != self._voice_language)
            )
            if state == self._state and title == self._last_title and not menu_changed:
                return
            self._state = state
            self._is_paused = paused_now
            self._writing_mode = writing_now
            self._voice_language = lang_now
            self._last_title = title
            if self._icon is not None and self._started:
                try:
                    self._icon.icon = self._cached_icons.get(state, self._cached_icons[AlertState.PAUSED])
                    self._icon.title = title[:120]
                    if menu_changed:
                        self._icon.update_menu()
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
