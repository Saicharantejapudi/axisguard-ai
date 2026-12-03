"""Tests for hardened Windows startup command construction."""

from __future__ import annotations

from pathlib import Path
import tempfile

import pytest

from axisguard.security import SecurityError
from axisguard.utils.startup import build_startup_command


def test_startup_command_strictly_quoted_and_rejects_temp_exe(tmp_path: Path) -> None:
    # Build inside workspace/non-temp mock dir? Note pytest tmp_path sits inside system TEMP on Windows!
    # Verify TEMP executable is explicitly blocked by security policy:
    temp_exe = Path(tempfile.gettempdir()) / "axisguard_test_dummy.exe"
    temp_exe.write_bytes(b"MZ")
    try:
        with pytest.raises(SecurityError):
            build_startup_command(temp_exe, frozen=True)
    finally:
        temp_exe.unlink(missing_ok=True)

    # Verify real Python interpreter (outside TEMP) produces strictly quoted command
    import sys

    cmd = build_startup_command(Path(sys.executable), minimized=True, frozen=False)
    assert cmd.startswith('"')
    assert '" -m axisguard --minimized' in cmd
