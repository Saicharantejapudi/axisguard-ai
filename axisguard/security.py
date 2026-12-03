"""Security primitives for AxisGuard: path safety, ACL hardening, integrity, and sanitization."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import hashlib
import hmac
import json
import math
import os
from pathlib import Path
import re
import subprocess
import tempfile
from typing import Any


class SecurityError(ValueError):
    """Raised when a security check or validation invariant is violated."""


_SID_PATTERN = re.compile(r"^S-1-\d+(?:-\d+)+$")
_SAFE_TOAST_CHARS = re.compile(r"[^A-Za-z0-9 .,:\-_()%°!/+]")
_SAFE_URL_SCHEME = "https://"


def resolve_safe_path(base_dir: Path, untrusted_path: str | Path) -> Path:
    """Resolve ``untrusted_path`` and verify it stays strictly within ``base_dir``.

    Rejects path traversal (``..``), drive escapes, and symlinks escaping ``base_dir``.
    """
    resolved_base = base_dir.resolve()
    candidate = Path(untrusted_path)
    if candidate.is_symlink():
        raise SecurityError(f"Refusing symlink path: {candidate}")

    target = (resolved_base / candidate).resolve() if not candidate.is_absolute() else candidate.resolve()
    if not target.is_relative_to(resolved_base):
        raise SecurityError(f"Path traversal blocked: {target} escapes {resolved_base}")
    return target


def get_current_windows_user_sid() -> str | None:
    """Return the current process user SID on Windows via Win32 Advapi32, or None."""
    if os.name != "nt":
        return None

    TOKEN_QUERY = 0x0008
    TokenUser = 1

    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    advapi32.OpenProcessToken.restype = wintypes.BOOL
    advapi32.GetTokenInformation.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    advapi32.GetTokenInformation.restype = wintypes.BOOL
    advapi32.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_wchar_p)]
    advapi32.ConvertSidToStringSidW.restype = wintypes.BOOL

    class _SID_AND_ATTRIBUTES(ctypes.Structure):
        _fields_ = [("Sid", ctypes.c_void_p), ("Attributes", wintypes.DWORD)]

    class _TOKEN_USER(ctypes.Structure):
        _fields_ = [("User", _SID_AND_ATTRIBUTES)]

    token = wintypes.HANDLE()
    if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), TOKEN_QUERY, ctypes.byref(token)):
        return None

    try:
        needed = wintypes.DWORD(0)
        advapi32.GetTokenInformation(token, TokenUser, None, 0, ctypes.byref(needed))
        if needed.value == 0:
            return None

        buf = (ctypes.c_ubyte * needed.value)()
        if not advapi32.GetTokenInformation(token, TokenUser, buf, needed.value, ctypes.byref(needed)):
            return None

        token_user = ctypes.cast(buf, ctypes.POINTER(_TOKEN_USER)).contents
        sid_str_ptr = ctypes.c_wchar_p()
        if not advapi32.ConvertSidToStringSidW(token_user.User.Sid, ctypes.byref(sid_str_ptr)):
            return None

        try:
            sid = sid_str_ptr.value or ""
            return sid if _SID_PATTERN.match(sid) else None
        finally:
            kernel32.LocalFree(ctypes.cast(sid_str_ptr, ctypes.c_void_p))
    finally:
        kernel32.CloseHandle(token)


def harden_windows_directory(directory: Path) -> bool:
    """Create ``directory`` and restrict its Windows ACL to the current user only."""
    directory.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        try:
            os.chmod(directory, 0o700)
            return True
        except OSError:
            return False

    sid = get_current_windows_user_sid()
    if not sid:
        return False

    resolved = str(directory.resolve())
    try:
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        result = subprocess.run(
            [
                "icacls.exe",
                resolved,
                "/inheritance:r",
                "/grant:r",
                f"*{sid}:(OI)(CI)F",
            ],
            capture_output=True,
            text=True,
            timeout=5,
            shell=False,
            startupinfo=si,
            check=False,
        )
        return result.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def atomic_write_text(target: Path, content: str, encoding: str = "utf-8") -> None:
    """Write ``content`` to ``target`` atomically using a temporary file and ``os.replace``."""
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_symlink():
        raise SecurityError(f"Refusing to overwrite symlink: {target}")

    fd, tmp_name = tempfile.mkstemp(prefix=".tmp_ag_", suffix=".tmp", dir=str(target.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding=encoding, newline="\n") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, target)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _reject_non_finite_constant(val: str) -> Any:
    raise SecurityError(f"Rejected non-standard JSON constant: {val}")


def read_bounded_json(path: Path, max_bytes: int = 262_144) -> dict[str, Any]:
    """Safely read and parse a JSON object with symlink, size, and NaN/Inf protections."""
    if path.is_symlink():
        raise SecurityError(f"Refusing symlink JSON file: {path}")

    stat = path.stat()
    if stat.st_size > max_bytes:
        raise SecurityError(f"JSON file exceeds size limit ({stat.st_size} > {max_bytes} bytes)")

    raw = path.read_text(encoding="utf-8")
    parsed = json.loads(raw, parse_constant=_reject_non_finite_constant)
    if not isinstance(parsed, dict):
        raise SecurityError("Top-level JSON configuration must be an object")
    return parsed


def sanitize_notification_text(text: str, max_len: int = 120) -> str:
    """Strictly allowlist characters safe for Windows toast XML/PowerShell templates."""
    if not isinstance(text, str):
        return ""
    cleaned = _SAFE_TOAST_CHARS.sub("", text).strip()
    return cleaned[:max_len]


def verify_sha256_bytes(data: bytes, expected_hex: str) -> bool:
    """Verify SHA-256 digest of ``data`` using constant-time comparison."""
    expected = expected_hex.strip().lower()
    if len(expected) != 64 or any(c not in "0123456789abcdef" for c in expected):
        return False
    actual = hashlib.sha256(data).hexdigest().lower()
    return hmac.compare_digest(actual, expected)


def clamp_finite_float(value: Any, default: float, min_val: float, max_val: float) -> float:
    """Validate and clamp a float value; rejects booleans, NaN, and Infinity."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    num = float(value)
    if not math.isfinite(num):
        return default
    return max(min_val, min(max_val, num))


def clamp_int(value: Any, default: int, min_val: int, max_val: int) -> int:
    """Validate and clamp an integer value; rejects booleans and non-integral floats."""
    if isinstance(value, bool) or not isinstance(value, int):
        return default
    return max(min_val, min(max_val, value))


def validate_https_url(url: str) -> str:
    """Ensure remote resource URLs strictly use HTTPS."""
    if not isinstance(url, str) or not url.startswith(_SAFE_URL_SCHEME):
        raise SecurityError(f"Only HTTPS URLs are permitted: {url!r}")
    return url
