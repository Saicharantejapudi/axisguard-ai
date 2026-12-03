"""Hardened Windows toast notification dispatcher for AxisGuard posture alerts."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import threading
from typing import Callable

from axisguard.config import get_resource_root
from axisguard.logger import get_logger
from axisguard.security import SecurityError, resolve_safe_path, sanitize_notification_text

_log = get_logger("alerts.toast")


def build_safe_toast_payload(title: str, message: str, app_id: str = "AxisGuard") -> tuple[str, str, str]:
    """Sanitize toast notification text fields against XML and PowerShell injection."""
    safe_app_id = sanitize_notification_text(app_id, max_len=48) or "AxisGuard"
    safe_title = sanitize_notification_text(title, max_len=80) or "AxisGuard Posture Alert"
    safe_message = sanitize_notification_text(message, max_len=160) or "Please check your posture."
    return safe_app_id, safe_title, safe_message


def validate_toast_icon(icon_path: Path | None, assets_dir: Path | None = None) -> str:
    """Validate optional toast icon path strictly inside trusted assets directory."""
    if icon_path is None:
        return ""
    base = assets_dir if assets_dir is not None else (get_resource_root() / "assets")
    try:
        resolved = resolve_safe_path(base, icon_path)
    except SecurityError:
        return ""
    if resolved.suffix.lower() not in {".png", ".ico"} or not resolved.is_file():
        return ""
    text = str(resolved)
    if any(ch in text for ch in ('"', "'", "$", "`", "@", "<", ">", ";", "|", "&", "\n", "\r")):
        return ""
    return text


class WindowsToastNotifier:
    """Non-blocking, injection-hardened Windows toast notification sender."""

    def __init__(
        self,
        app_id: str = "AxisGuard",
        enabled: bool = True,
        icon_path: Path | None = None,
        sender: Callable[[str, str, str, str], None] | None = None,
    ) -> None:
        self._app_id = sanitize_notification_text(app_id, max_len=48) or "AxisGuard"
        self._enabled = bool(enabled)
        self._icon = validate_toast_icon(icon_path)
        self._sender = sender
        self._lock = threading.Lock()
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="axisguard-toast")
        self._closed = False

    @property
    def enabled(self) -> bool:
        return self._enabled

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)

    def _dispatch_sync(self, app_id: str, title: str, msg: str, icon: str) -> None:
        if self._sender is not None:
            self._sender(app_id, title, msg, icon)
            return
        if os.name != "nt":
            return

        try:
            from winotify import Notification

            toast = Notification(
                app_id=app_id,
                title=title,
                msg=msg,
                icon=icon,
                duration="short",
            )
            toast.show()
        except Exception as exc:
            _log.warning("Windows toast notification failed: %s", exc)

    def notify(self, title: str, message: str) -> bool:
        """Queue a sanitized Windows toast notification without blocking."""
        if not self._enabled or self._closed:
            return False

        safe_app_id, safe_title, safe_msg = build_safe_toast_payload(title, message, self._app_id)
        with self._lock:
            if self._closed:
                return False
            self._executor.submit(self._dispatch_sync, safe_app_id, safe_title, safe_msg, self._icon)
            return True

    def close(self) -> None:
        with self._lock:
            if not self._closed:
                self._closed = True
                self._executor.shutdown(wait=False, cancel_futures=True)
