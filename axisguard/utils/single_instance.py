"""Windows named-mutex single-instance guard to prevent webcam contention."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
import re
from typing import Optional

from axisguard.security import get_current_windows_user_sid

_ERROR_ALREADY_EXISTS = 183
_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9_\-]")


class SingleInstanceGuard:
    """Prevents multiple AxisGuard processes for the same user from contending over the webcam."""

    def __init__(self, mutex_name: Optional[str] = None) -> None:
        sid = get_current_windows_user_sid() or "user"
        raw_name = mutex_name or f"Local\\AxisGuard_Instance_{_SAFE_NAME_RE.sub('_', sid)}"
        self._name = raw_name[:120]
        self._handle: Optional[int] = None
        self._already_running = False

    @property
    def already_running(self) -> bool:
        return self._already_running

    def acquire(self) -> bool:
        """Attempt to acquire the per-user mutex; returns False if another instance holds it."""
        if os.name != "nt":
            return True

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL

        ctypes.set_last_error(0)
        handle = kernel32.CreateMutexW(None, True, self._name)
        last_err = ctypes.get_last_error()
        if not handle:
            return True

        if last_err == _ERROR_ALREADY_EXISTS:
            kernel32.CloseHandle(handle)
            self._already_running = True
            return False

        self._handle = int(handle)
        self._already_running = False
        return True

    def release(self) -> None:
        if os.name != "nt" or self._handle is None:
            return
        try:
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.ReleaseMutex.argtypes = [wintypes.HANDLE]
            kernel32.ReleaseMutex.restype = wintypes.BOOL
            kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
            kernel32.CloseHandle.restype = wintypes.BOOL
            kernel32.ReleaseMutex(wintypes.HANDLE(self._handle))
            kernel32.CloseHandle(wintypes.HANDLE(self._handle))
        finally:
            self._handle = None

    def __enter__(self) -> SingleInstanceGuard:
        self.acquire()
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.release()
