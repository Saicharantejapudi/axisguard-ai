"""Floating top-center warning pill displaying the active posture issue."""

from __future__ import annotations

import tkinter as tk

import customtkinter as ctk

from axisguard.ui.overlay_utils import show_no_activate


class FloatingWarningPill:
    """Non-intrusive always-on-top warning pill centered near the top of the screen."""

    def __init__(self, master: tk.Misc) -> None:
        self._master = master
        self._visible = False
        self._window: ctk.CTkToplevel | None = None
        self._dot_label: ctk.CTkLabel | None = None
        self._text_label: ctk.CTkLabel | None = None
        self._current_text = ""

    @property
    def is_visible(self) -> bool:
        return self._visible

    def _ensure_window(self) -> ctk.CTkToplevel:
        if self._window is not None and self._window.winfo_exists():
            return self._window

        win = ctk.CTkToplevel(self._master)
        win.withdraw()
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        try:
            win.attributes("-alpha", 0.94)
        except Exception:
            pass

        win.configure(fg_color="#11151E")
        card = ctk.CTkFrame(
            win,
            fg_color="#161B26",
            border_color="#EF4444",
            border_width=2,
            corner_radius=20,
        )
        card.pack(fill="both", expand=True, padx=2, pady=2)

        inner = ctk.CTkFrame(card, fg_color="transparent")
        inner.pack(padx=16, pady=8)

        dot = ctk.CTkLabel(
            inner,
            text="●",
            text_color="#EF4444",
            font=("Segoe UI", 14, "bold"),
        )
        dot.pack(side="left", padx=(0, 8))

        label = ctk.CTkLabel(
            inner,
            text="Check Posture",
            text_color="#F8FAFC",
            font=("Segoe UI", 13, "bold"),
        )
        label.pack(side="left")

        self._window = win
        self._dot_label = dot
        self._text_label = label
        return win

    def show_issue(self, issue: str, is_warning_only: bool = False) -> None:
        """Display or update the floating pill with the active posture issue."""
        win = self._ensure_window()
        accent = "#F59E0B" if is_warning_only else "#EF4444"
        display_text = f"AxisGuard · {issue}" if issue else "AxisGuard · Check Posture"

        if self._text_label is not None and display_text != self._current_text:
            self._text_label.configure(text=display_text)
            self._current_text = display_text

        if self._dot_label is not None:
            self._dot_label.configure(text_color=accent)

        for child in win.winfo_children():
            if isinstance(child, ctk.CTkFrame):
                child.configure(border_color=accent)

        win.update_idletasks()
        req_w = max(220, win.winfo_reqwidth())
        req_h = max(42, win.winfo_reqheight())
        screen_w = win.winfo_screenwidth()
        x_pos = max(0, (screen_w - req_w) // 2)
        y_pos = 18
        win.geometry(f"{req_w}x{req_h}+{x_pos}+{y_pos}")

        if not self._visible:
            show_no_activate(win)
            self._visible = True

    def hide(self) -> None:
        """Hide the floating pill immediately without destroying it."""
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
        self._visible = False
