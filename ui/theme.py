# -*- coding: utf-8 -*-
"""Apple macOS Sonoma / Sequoia inspired design tokens & ttk styling."""

from __future__ import annotations

from tkinter import ttk

FONT_FAMILY = "Microsoft YaHei UI"

THEMES: dict[str, dict[str, str]] = {
    "apple_light": {
        "name": "apple_light",
        "bg": "#F5F5F7",
        "sidebar": "#ECECEF",
        "toolbar": "#FBFBFD",
        "card": "#FFFFFF",
        "well": "#F2F2F7",
        "well_hover": "#E5E5EA",
        "border": "#E2E2E7",
        "border_strong": "#D1D1D6",
        "text": "#1D1D1F",
        "muted": "#6E6E73",
        "subtle": "#8E8E93",
        "accent": "#007AFF",
        "accent_hover": "#0066D6",
        "green": "#34C759",
        "green_hover": "#28B34B",
        "red": "#FF3B30",
        "red_hover": "#E02E24",
        "orange": "#FF9500",
        "indigo": "#5856D6",
        "seg_bg": "#E5E5EA",
        "seg_active": "#FFFFFF",
        "video_bg": "#111114",
        "video_fg": "#98989D",
        "pill_bg": "#E8F2FF",
        "pill_fg": "#007AFF",
        "log_bg": "#FAFAFC",
    },
    "apple_dark": {
        "name": "apple_dark",
        "bg": "#161618",
        "sidebar": "#1D1D20",
        "toolbar": "#1C1C1F",
        "card": "#242428",
        "well": "#2C2C31",
        "well_hover": "#36363C",
        "border": "#34343A",
        "border_strong": "#48484F",
        "text": "#F5F5F7",
        "muted": "#98989D",
        "subtle": "#6E6E73",
        "accent": "#0A84FF",
        "accent_hover": "#2B95FF",
        "green": "#30D158",
        "green_hover": "#25BC4B",
        "red": "#FF453A",
        "red_hover": "#E5362C",
        "orange": "#FF9F0A",
        "indigo": "#5E5CE6",
        "seg_bg": "#2C2C31",
        "seg_active": "#3E3E45",
        "video_bg": "#0B0B0D",
        "video_fg": "#8E8E93",
        "pill_bg": "#1B2E45",
        "pill_fg": "#409CFF",
        "log_bg": "#1B1B1E",
    },
}


def get_palette(name: str | None) -> dict[str, str]:
    return THEMES.get(name or "apple_light", THEMES["apple_light"])


def apply_apple_style(root, palette: dict[str, str]) -> ttk.Style:
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except Exception:
        pass

    style.configure(".", background=palette["bg"], foreground=palette["text"], font=(FONT_FAMILY, 9))
    style.configure("TFrame", background=palette["bg"])
    style.configure("Card.TFrame", background=palette["card"])
    style.configure("Sidebar.TFrame", background=palette["sidebar"])
    style.configure("Toolbar.TFrame", background=palette["toolbar"])

    style.configure("TLabel", background=palette["bg"], foreground=palette["text"], font=(FONT_FAMILY, 9))
    style.configure("Card.TLabel", background=palette["card"], foreground=palette["text"], font=(FONT_FAMILY, 9))
    style.configure("CardMuted.TLabel", background=palette["card"], foreground=palette["muted"], font=(FONT_FAMILY, 8))
    style.configure("CardHead.TLabel", background=palette["card"], foreground=palette["text"], font=(FONT_FAMILY, 10, "bold"))
    style.configure("Muted.TLabel", background=palette["bg"], foreground=palette["muted"], font=(FONT_FAMILY, 8))
    style.configure("Toolbar.TLabel", background=palette["toolbar"], foreground=palette["text"], font=(FONT_FAMILY, 11, "bold"))
    style.configure("ToolbarSub.TLabel", background=palette["toolbar"], foreground=palette["muted"], font=(FONT_FAMILY, 8))

    style.configure("TEntry", fieldbackground=palette["well"], foreground=palette["text"],
                    bordercolor=palette["border"], lightcolor=palette["accent"],
                    darkcolor=palette["border"], insertcolor=palette["text"], padding=(8, 6))
    style.configure("TCombobox", fieldbackground=palette["well"], background=palette["well"],
                    foreground=palette["text"], arrowcolor=palette["muted"],
                    bordercolor=palette["border"], padding=(6, 5))
    style.map("TCombobox",
              fieldbackground=[("readonly", palette["well"])],
              foreground=[("readonly", palette["text"])],
              selectbackground=[("readonly", palette["well"])],
              selectforeground=[("readonly", palette["text"])])
    style.configure("TSpinbox", fieldbackground=palette["well"], foreground=palette["text"],
                    bordercolor=palette["border"], arrowcolor=palette["muted"], padding=(6, 4))
    style.configure("Horizontal.TScale", background=palette["card"], troughcolor=palette["well"],
                    bordercolor=palette["border"], lightcolor=palette["accent"], darkcolor=palette["accent"])
    style.configure("TSeparator", background=palette["border"])
    return style
