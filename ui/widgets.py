# -*- coding: utf-8 -*-
"""Custom Apple-style Tkinter widgets: RoundedCard, AppleButton, SegmentedControl, Toggle, Sparkline."""

from __future__ import annotations

import tkinter as tk
from ui.theme import FONT_FAMILY


def _draw_rounded_rect(canvas: tk.Canvas, x1: float, y1: float, x2: float, y2: float,
                       r: float, **kwargs) -> int:
    r = max(0.0, min(r, (x2 - x1) / 2.0, (y2 - y1) / 2.0))
    pts = [
        x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
        x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
        x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
    ]
    return canvas.create_polygon(pts, smooth=True, splinesteps=24, **kwargs)


class RoundedCard(tk.Frame):
    """Elevated Apple-style card with clean hairline border and generous padding."""

    def __init__(self, parent, palette: dict, padding: int = 12, **kw):
        super().__init__(
            parent,
            bg=palette["card"],
            highlightbackground=palette["border"],
            highlightcolor=palette["border"],
            highlightthickness=1,
            bd=0,
            **kw,
        )
        self.inner = tk.Frame(self, bg=palette["card"], bd=0)
        self.inner.pack(fill="both", expand=True, padx=padding, pady=padding)


class AppleButton(tk.Canvas):
    """Smooth pill/rounded macOS button with hover & disabled states."""

    def __init__(self, parent, text: str, command, palette: dict,
                 kind: str = "secondary", height: int = 34, radius: int = 9,
                 width: int | None = None, font_size: int = 9):
        self.palette = palette
        self.kind = kind
        self.command = command
        self._text = text
        self._radius = radius
        self._hover = False
        self._disabled = False
        self._font = (FONT_FAMILY, font_size, "bold" if kind in ("primary", "success", "danger") else "normal")
        est_w = width or max(84, len(text) * (font_size + 6) + 28)
        bg_parent = parent.cget("bg") if hasattr(parent, "cget") else palette["bg"]
        super().__init__(parent, width=est_w, height=height, bg=bg_parent,
                         highlightthickness=0, bd=0, cursor="hand2")
        self.bind("<Configure>", lambda _e: self._redraw())
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonRelease-1>", self._on_click)
        self._redraw()

    def _colors(self):
        p = self.palette
        if self._disabled:
            return p["well"], p["subtle"], p["border"]
        if self.kind == "primary":
            return (p["accent_hover"] if self._hover else p["accent"]), "#FFFFFF", ""
        if self.kind == "success":
            return (p["green_hover"] if self._hover else p["green"]), "#FFFFFF", ""
        if self.kind == "danger":
            return (p["red_hover"] if self._hover else p["red"]), "#FFFFFF", ""
        return (p["well_hover"] if self._hover else p["well"]), p["text"], p["border"]

    def _redraw(self):
        self.delete("all")
        w, h = max(self.winfo_width(), int(self["width"])), max(self.winfo_height(), int(self["height"]))
        fill, fg, outline = self._colors()
        _draw_rounded_rect(self, 1, 1, w - 1, h - 1, self._radius,
                           fill=fill, outline=outline, width=1 if outline else 0)
        self.create_text(w / 2, h / 2, text=self._text, fill=fg, font=self._font)

    def set_text(self, text: str):
        self._text = text
        self._redraw()

    def set_kind(self, kind: str):
        self.kind = kind
        self._redraw()

    def set_disabled(self, disabled: bool):
        self._disabled = bool(disabled)
        self.configure(cursor="arrow" if self._disabled else "hand2")
        self._redraw()

    def _on_enter(self, _e):
        if not self._disabled:
            self._hover = True
            self._redraw()

    def _on_leave(self, _e):
        self._hover = False
        self._redraw()

    def _on_click(self, _e):
        if not self._disabled and self.command:
            self.command()


class AppleSegmentedControl(tk.Canvas):
    """Authentic macOS segmented pill control."""

    def __init__(self, parent, options: list[tuple[str, str]], value: str,
                 on_change, palette: dict, height: int = 32, width: int = 240):
        self.options = options
        self.value = value
        self.on_change = on_change
        self.palette = palette
        bg_parent = parent.cget("bg") if hasattr(parent, "cget") else palette["bg"]
        super().__init__(parent, width=width, height=height, bg=bg_parent,
                         highlightthickness=0, bd=0, cursor="hand2")
        self.bind("<Configure>", lambda _e: self._redraw())
        self.bind("<ButtonRelease-1>", self._on_click)
        self._redraw()

    def set_value(self, value: str, notify: bool = False):
        if value == self.value:
            return
        self.value = value
        self._redraw()
        if notify and self.on_change:
            self.on_change(value)

    def set_options(self, options: list[tuple[str, str]]):
        self.options = options
        self._redraw()

    def _redraw(self):
        self.delete("all")
        w = max(self.winfo_width(), int(self["width"]))
        h = max(self.winfo_height(), int(self["height"]))
        p = self.palette
        _draw_rounded_rect(self, 1, 1, w - 1, h - 1, 9, fill=p["seg_bg"], outline="")
        n = max(len(self.options), 1)
        seg_w = (w - 6) / n
        for idx, (val, label) in enumerate(self.options):
            x1 = 3 + idx * seg_w
            x2 = x1 + seg_w
            active = val == self.value
            if active:
                _draw_rounded_rect(self, x1, 3, x2, h - 3, 7,
                                   fill=p["seg_active"], outline=p["border"], width=1)
            self.create_text(
                (x1 + x2) / 2, h / 2, text=label,
                fill=p["text"] if active else p["muted"],
                font=(FONT_FAMILY, 9, "bold" if active else "normal"),
            )

    def _on_click(self, ev):
        w = max(self.winfo_width(), int(self["width"]))
        n = max(len(self.options), 1)
        idx = int(ev.x / (w / n))
        idx = max(0, min(n - 1, idx))
        val = self.options[idx][0]
        if val != self.value:
            self.value = val
            self._redraw()
            if self.on_change:
                self.on_change(val)


class AppleToggle(tk.Canvas):
    """Authentic iOS / macOS pill toggle switch."""

    def __init__(self, parent, value: bool, on_change, palette: dict):
        self.value = bool(value)
        self.on_change = on_change
        self.palette = palette
        bg_parent = parent.cget("bg") if hasattr(parent, "cget") else palette["card"]
        super().__init__(parent, width=42, height=24, bg=bg_parent,
                         highlightthickness=0, bd=0, cursor="hand2")
        self.bind("<ButtonRelease-1>", self._toggle)
        self._redraw()

    def set_value(self, value: bool):
        self.value = bool(value)
        self._redraw()

    def _toggle(self, _e):
        self.value = not self.value
        self._redraw()
        if self.on_change:
            self.on_change(self.value)

    def _redraw(self):
        self.delete("all")
        p = self.palette
        track = p["green"] if self.value else p["border_strong"]
        _draw_rounded_rect(self, 1, 1, 41, 23, 11, fill=track, outline="")
        cx = 29 if self.value else 13
        self.create_oval(cx - 9, 3, cx + 9, 21, fill="#FFFFFF", outline="")


class FocusSparkline(tk.Canvas):
    """Minimalist Apple Health-inspired live classroom focus-rate sparkline."""

    def __init__(self, parent, palette: dict, width: int = 160, height: int = 38):
        self.palette = palette
        self.points: list[float] = [100.0]
        super().__init__(parent, width=width, height=height, bg=palette["card"],
                         highlightthickness=0, bd=0)
        self.bind("<Configure>", lambda _e: self._redraw())
        self._redraw()

    def push(self, val: float):
        self.points.append(max(0.0, min(100.0, float(val))))
        if len(self.points) > 45:
            self.points = self.points[-45:]
        self._redraw()

    def reset(self):
        self.points = [100.0]
        self._redraw()

    def _redraw(self):
        self.delete("all")
        w = max(self.winfo_width(), int(self["width"]))
        h = max(self.winfo_height(), int(self["height"]))
        p = self.palette
        # Subtle 50% baseline
        self.create_line(2, h * 0.5, w - 2, h * 0.5, fill=p["border"], dash=(2, 3))
        if len(self.points) < 2:
            val = self.points[0] if self.points else 100.0
            y = h - 4 - (val / 100.0) * (h - 8)
            self.create_line(2, y, w - 2, y, fill=p["accent"], width=2)
            return
        coords = []
        step = (w - 4) / max(len(self.points) - 1, 1)
        for i, v in enumerate(self.points):
            x = 2 + i * step
            y = h - 4 - (v / 100.0) * (h - 8)
            coords.extend([x, y])
        line_col = p["green"] if self.points[-1] >= 80 else (p["orange"] if self.points[-1] >= 60 else p["red"])
        self.create_line(*coords, fill=line_col, width=2, smooth=True)
