"""Dark-mode CustomTkinter dashboard, overlays, and system tray integration."""

from __future__ import annotations

import os
from pathlib import Path
import sys


def ensure_tcl_tk_paths() -> None:
    """Fix Python 3.13 Windows venv Tcl/Tk library discovery when not frozen."""
    if os.name != "nt" or getattr(sys, "frozen", False):
        return
    tcl_root = Path(sys.base_prefix) / "tcl"
    tcl_dir = tcl_root / "tcl8.6"
    tk_dir = tcl_root / "tk8.6"
    if tcl_dir.is_dir():
        os.environ.setdefault("TCL_LIBRARY", str(tcl_dir))
    if tk_dir.is_dir():
        os.environ.setdefault("TK_LIBRARY", str(tk_dir))


ensure_tcl_tk_paths()
