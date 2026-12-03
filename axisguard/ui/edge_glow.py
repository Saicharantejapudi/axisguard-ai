"""Optional subtle screen-edge visual alert indicator (click-through on Windows)."""

from __future__ import annotations

import os
import tkinter as tk

from axisguard.ui.overlay_utils import show_no_activate

_TRANSPARENT_KEY = "#010203"


class ScreenEdgeGlow:
    """Renders a subtle, non-interactive screen-edge border when posture alert is active."""

    def __init__(self, master: tk.Misc, thickness: int = 8, alpha: float = 0.38) -> None:
        self._master = master
        self._thickness = max(4, min(20, int(thickness)))
        self._alpha = max(0.10, min(0.75, float(alpha)))
        self._visible = False
        self._window: tk.Toplevel | None = None
        self._canvas: tk.Canvas | None = None
        self._rect_ids: list[int] = []

    @property
    def is_visible(self) -> bool:
        return self._visible

    def _ensure_window(self) -> tk.Toplevel:
        if self._window is not None and self._window.winfo_exists():
            return self._window

        win = tk.Toplevel(self._master)
        win.withdraw()
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        if os.name == "nt":
            try:
                win.attributes("-transparentcolor", _TRANSPARENT_KEY)
            except Exception:
                pass
        try:
            win.attributes("-alpha", self._alpha)
        except Exception:
            pass

        sw = max(640, win.winfo_screenwidth())
        sh = max(480, win.winfo_screenheight())
        win.geometry(f"{sw}x{sh}+0+0")
        win.configure(bg=_TRANSPARENT_KEY)

        canvas = tk.Canvas(
            win,
            width=sw,
            height=sh,
            bg=_TRANSPARENT_KEY,
            highlightthickness=0,
            bd=0,
        )
        canvas.pack(fill="both", expand=True)

        t = self._thickness
        # Draw outer soft crimson bars along screen perimeter
        rects = [
            canvas.create_rectangle(0, 0, sw, t, fill="#EF4444", outline=""),
            canvas.create_rectangle(0, sh - t, sw, sh, fill="#EF4444", outline=""),
            canvas.create_rectangle(0, t, t, sh - t, fill="#EF4444", outline=""),
            canvas.create_rectangle(sw - t, t, sw, sh - t, fill="#EF4444", outline=""),
        ]

        self._window = win
        self._canvas = canvas
        self._rect_ids = rects
        return win

    def show(self, color: str = "#EF4444") -> None:
        """Display the subtle screen-edge alert border without stealing focus."""
        win = self._ensure_window()
        if self._canvas is not None:
            for item_id in self._rect_ids:
                self._canvas.itemconfigure(item_id, fill=color)
        if not self._visible:
            show_no_activate(win)
            self._visible = True

    def hide(self) -> None:
        """Hide the edge indicator immediately."""
        if self._window is not None and self._window.winfo_exists():
            self._window.withdraw()
        self._visible = False

    def destroy(self) -> None:
        if self._window is not None and self._window.winfo_exists():
            try:
                self._window.destroy()
            except Exception:
                pass
        self._window = None
        self._canvas = None
        self._rect_ids.clear()
        self._visible = False
