"""Hardened Windows HKCU launch-on-startup registration helper."""

from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile
from typing import Optional

from axisguard.logger import get_logger
from axisguard.security import SecurityError

_log = get_logger("utils.startup")

RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_VALUE_NAME = "AxisGuard"


def _is_inside_temp_dir(target: Path) -> bool:
    try:
        temp_root = Path(tempfile.gettempdir()).resolve()
        return target.resolve().is_relative_to(temp_root)
    except Exception:
        return False


def build_startup_command(
    executable_path: Optional[Path] = None,
    *,
    minimized: bool = True,
    frozen: Optional[bool] = None,
) -> str:
    """Construct a strictly quoted Windows Run registry command line.

    Quoting the executable path prevents unquoted path hijacking vulnerabilities.
    """
    is_frozen = getattr(sys, "frozen", False) if frozen is None else frozen
    exe = (executable_path or Path(sys.executable)).resolve()

    if not is_frozen and exe.name.lower() == "python.exe":
        pyw = exe.with_name("pythonw.exe")
        if pyw.is_file():
            exe = pyw.resolve()

    if exe.is_symlink():
        raise SecurityError(f"Refusing symlink startup executable: {exe}")
    if not exe.is_file():
        raise SecurityError(f"Startup executable does not exist: {exe}")
    if _is_inside_temp_dir(exe):
        raise SecurityError(f"Refusing startup registration from temporary directory: {exe}")

    exe_str = str(exe)
    if any(ch in exe_str for ch in ('"', "\r", "\n", "\0")):
        raise SecurityError("Invalid characters in executable path")

    flag = " --minimized" if minimized else ""
    if is_frozen:
        return f'"{exe_str}"{flag}'
    return f'"{exe_str}" -m axisguard{flag}'


def is_launch_on_startup_enabled() -> bool:
    """Return True if the HKCU Run entry for AxisGuard exists."""
    if os.name != "nt":
        return False
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, APP_VALUE_NAME)
            return isinstance(val, str) and bool(val.strip())
    except OSError:
        return False


def set_launch_on_startup(enabled: bool, minimized: bool = True) -> bool:
    """Enable or disable AxisGuard in HKCU Run without admin elevation."""
    if os.name != "nt":
        return False
    try:
        import winreg

        with winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_SET_VALUE
        ) as key:
            if enabled:
                cmd = build_startup_command(minimized=minimized)
                winreg.SetValueEx(key, APP_VALUE_NAME, 0, winreg.REG_SZ, cmd)
                _log.info("Enabled Windows launch-on-startup")
            else:
                try:
                    winreg.DeleteValue(key, APP_VALUE_NAME)
                    _log.info("Disabled Windows launch-on-startup")
                except FileNotFoundError:
                    pass
        return True
    except (OSError, SecurityError) as exc:
        _log.warning("Failed updating Windows startup setting: %s", exc)
        return False
