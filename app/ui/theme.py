from __future__ import annotations

import customtkinter as ctk

# Zano-inspired dark palette
BG_APP = "#0B1120"
BG_PANEL = "#111827"
BG_CARD = "#1E293B"
BG_INPUT = "#0F172A"
BORDER_SUBTLE = "#334155"

TEXT_PRIMARY = "#F8FAFC"
TEXT_SECONDARY = "#94A3B8"
TEXT_MUTED = "#64748B"

ACCENT_PRIMARY = "#2563EB"
ACCENT_HOVER = "#1D4ED8"
ACCENT_TEAL = "#14B8A6"

STATUS_GREEN = "#10B981"
STATUS_YELLOW = "#F59E0B"
STATUS_RED = "#EF4444"
STATUS_GRAY = "#64748B"

FONT_TITLE = ("Segoe UI", 18, "bold")
FONT_SUBTITLE = ("Segoe UI", 14, "bold")
FONT_BODY = ("Segoe UI", 12)
FONT_BODY_BOLD = ("Segoe UI", 12, "bold")
FONT_SMALL = ("Segoe UI", 11)
FONT_MONO = ("Consolas", 11)
FONT_CODE_BIG = ("Consolas", 20, "bold")


def init_ctk_theme() -> None:
    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("blue")


def style_card(frame: ctk.CTkFrame) -> None:
    frame.configure(
        fg_color=BG_CARD,
        border_width=1,
        border_color=BORDER_SUBTLE,
        corner_radius=10,
    )
