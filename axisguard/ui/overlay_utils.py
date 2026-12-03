"""Shared Windows non-focus-stealing click-through overlay helpers."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
import tkinter as tk

_GWL_EXSTYLE = -20
_WS_EX_TRANSPARENT = 0x00000020
_WS_EX_TOOLWINDOW = 0x00000080
_WS_EX_NOACTIVATE = 0x08000000
_GA_ROOT = 2
_SWP_NOSIZE = 0x0001
_SWP_NOMOVE = 0x0002
_SWP_NOZORDER = 0x0004
_SWP_NOACTIVATE = 0x0010
_SWP_FRAMECHANGED = 0x0020
_SW_SHOWNOACTIVATE = 4


def get_toplevel_hwnd(widget: tk.Misc) -> int | None:
    """Resolve the Win32 top-level HWND for a Tk/CTk Toplevel widget."""
    if os.name != "nt":
        return None
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        user32.GetAncestor.restype = wintypes.HWND
        hwnd = user32.GetAncestor(wintypes.HWND(widget.winfo_id()), _GA_ROOT)
        return int(hwnd) if hwnd else int(widget.winfo_id())
    except Exception:
        return None


def configure_overlay_window(widget: tk.Misc, click_through: bool = True) -> None:
    """Make a Tk/CTk Toplevel non-activating, hidden from Alt-Tab, and optionally click-through."""
    hwnd = get_toplevel_hwnd(widget)
    if not hwnd:
        return
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.GetWindowLongW.restype = ctypes.c_long
        user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
        user32.SetWindowLongW.restype = ctypes.c_long
        user32.SetWindowPos.argtypes = [
            wintypes.HWND,
            wintypes.HWND,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint,
        ]
        user32.SetWindowPos.restype = wintypes.BOOL

        ex_style = user32.GetWindowLongW(wintypes.HWND(hwnd), _GWL_EXSTYLE)
        ex_style |= _WS_EX_TOOLWINDOW | _WS_EX_NOACTIVATE
        if click_through:
            ex_style |= _WS_EX_TRANSPARENT
        user32.SetWindowLongW(wintypes.HWND(hwnd), _GWL_EXSTYLE, ex_style)
        user32.SetWindowPos(
            wintypes.HWND(hwnd),
            None,
            0,
            0,
            0,
            0,
            _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOZORDER | _SWP_NOACTIVATE | _SWP_FRAMECHANGED,
        )
    except Exception:
        pass


def show_no_activate(widget: tk.Toplevel) -> None:
    """Display an overlay Toplevel without stealing keyboard focus."""
    widget.deiconify()
    configure_overlay_window(widget, click_through=True)
    if os.name == "nt":
        hwnd = get_toplevel_hwnd(widget)
        if hwnd:
            try:
                user32 = ctypes.WinDLL("user32", use_last_error=True)
                user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
                user32.ShowWindow.restype = wintypes.BOOL
                user32.ShowWindow(wintypes.HWND(hwnd), _SW_SHOWNOACTIVATE)
            except Exception:
                pass
