"""Dark navy and blue theme for the Random Reminder Tkinter interface."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk


COLORS = {
    "background": "#0B1220",
    "panel": "#111C2F",
    "panel_alt": "#1A2942",
    "input": "#0F1A2B",
    "border": "#263750",
    "text": "#F4F7FB",
    "muted": "#9BAAC0",
    "blue": "#3B82F6",
    "blue_hover": "#2563EB",
    "blue_pressed": "#1D4ED8",
    "selection": "#214D8F",
    "white": "#FFFFFF",
}

FONT = ("Segoe UI", 10)
FONT_BOLD = ("Segoe UI", 10, "bold")


def configure_theme(root: tk.Tk) -> None:
    """Configure ttk styles and Tk option defaults once at application startup."""
    root.configure(background=COLORS["background"])
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass

    bg = COLORS["background"]
    panel = COLORS["panel"]
    panel_alt = COLORS["panel_alt"]
    field = COLORS["input"]
    border = COLORS["border"]
    text = COLORS["text"]
    muted = COLORS["muted"]
    blue = COLORS["blue"]

    style.configure(".", background=bg, foreground=text, font=FONT)
    style.configure("TFrame", background=bg)
    style.configure("Card.TFrame", background=panel)
    style.configure("TLabel", background=bg, foreground=text, font=FONT)
    style.configure(
        "Title.TLabel", background=bg, foreground=text,
        font=("Segoe UI", 19, "bold"),
    )
    style.configure(
        "Subtitle.TLabel", background=bg, foreground=muted,
        font=("Segoe UI", 10),
    )
    style.configure("Muted.TLabel", background=bg, foreground=muted)

    style.configure(
        "TLabelframe", background=panel, foreground=text,
        bordercolor=border, lightcolor=border, darkcolor=border,
        relief="solid", padding=12,
    )
    style.configure(
        "TLabelframe.Label", background=panel, foreground=blue,
        font=FONT_BOLD,
    )

    style.configure(
        "TEntry", fieldbackground=field, foreground=text,
        bordercolor=border, lightcolor=border, darkcolor=border,
        padding=(8, 6),
    )
    style.map("TEntry", bordercolor=[("focus", blue)])
    style.configure(
        "TCombobox", fieldbackground=field, background=field,
        foreground=text, arrowcolor=text, bordercolor=border,
        lightcolor=border, darkcolor=border, padding=(8, 6),
    )
    style.map(
        "TCombobox",
        fieldbackground=[("readonly", field), ("focus", field)],
        foreground=[("readonly", text)],
        selectbackground=[("readonly", COLORS["selection"])],
        selectforeground=[("readonly", text)],
    )

    style.configure(
        "TButton", background=panel_alt, foreground=text,
        bordercolor=border, lightcolor=border, darkcolor=border,
        padding=(12, 7), font=FONT, relief="flat",
    )
    style.map(
        "TButton",
        background=[("pressed", COLORS["blue_pressed"]), ("active", "#263B5B")],
        foreground=[("disabled", muted)],
    )
    style.configure(
        "Accent.TButton", background=blue, foreground=COLORS["white"],
        bordercolor=blue, lightcolor=blue, darkcolor=blue,
        padding=(14, 8), font=FONT_BOLD, relief="flat",
    )
    style.map(
        "Accent.TButton",
        background=[("pressed", COLORS["blue_pressed"]), ("active", COLORS["blue_hover"])],
        foreground=[("disabled", "#D5DFEE")],
    )

    style.configure(
        "Treeview", background=panel, fieldbackground=panel,
        foreground=text, rowheight=34, borderwidth=0,
        font=FONT,
    )
    style.map(
        "Treeview",
        background=[("selected", COLORS["selection"])],
        foreground=[("selected", COLORS["white"])],
    )
    style.configure(
        "Treeview.Heading", background=panel_alt, foreground=text,
        font=FONT_BOLD, relief="flat", padding=(10, 9),
    )
    style.map("Treeview.Heading", background=[("active", "#263B5B")])
    style.configure(
        "TScrollbar", background=panel_alt, troughcolor=bg,
        bordercolor=bg, arrowcolor=muted,
    )
    style.configure("TSeparator", background=border)
    style.configure(
        "Blue.Horizontal.TProgressbar",
        troughcolor=panel_alt,
        background=blue,
        bordercolor=panel_alt,
        lightcolor=blue,
        darkcolor=blue,
        thickness=10,
    )

    # Classic Tk widgets (Listbox, Spinbox and Text) do not use ttk styles.
    root.option_add("*Listbox.background", panel)
    root.option_add("*Listbox.foreground", text)
    root.option_add("*Listbox.selectBackground", blue)
    root.option_add("*Listbox.selectForeground", COLORS["white"])
    root.option_add("*Listbox.highlightBackground", border)
    root.option_add("*Listbox.highlightColor", blue)
    root.option_add("*Spinbox.background", field)
    root.option_add("*Spinbox.foreground", text)
    root.option_add("*Spinbox.buttonBackground", panel_alt)
    root.option_add("*Spinbox.insertBackground", text)
    root.option_add("*Spinbox.selectBackground", blue)
    root.option_add("*Spinbox.selectForeground", COLORS["white"])
    root.option_add("*Spinbox.highlightBackground", border)
    root.option_add("*Spinbox.highlightColor", blue)
    root.option_add("*Text.background", field)
    root.option_add("*Text.foreground", text)
    root.option_add("*Text.insertBackground", text)
    root.option_add("*Text.selectBackground", blue)
    root.option_add("*Text.selectForeground", COLORS["white"])

    # Match the drop-down list shown by ttk.Combobox.
    root.option_add("*TCombobox*Listbox.background", panel)
    root.option_add("*TCombobox*Listbox.foreground", text)
    root.option_add("*TCombobox*Listbox.selectBackground", blue)
    root.option_add("*TCombobox*Listbox.selectForeground", COLORS["white"])


def apply_window_theme(window: tk.Toplevel) -> None:
    """Apply the dark background to a window and its classic Tk child widgets."""
    window.configure(background=COLORS["background"])

    def style_children(parent: tk.Misc) -> None:
        for widget in parent.winfo_children():
            if isinstance(widget, tk.Listbox):
                widget.configure(
                    background=COLORS["panel"], foreground=COLORS["text"],
                    selectbackground=COLORS["blue"], selectforeground=COLORS["white"],
                    highlightbackground=COLORS["border"], highlightcolor=COLORS["blue"],
                    relief="flat", borderwidth=0,
                )
            elif isinstance(widget, tk.Spinbox):
                widget.configure(
                    background=COLORS["input"], foreground=COLORS["text"],
                    buttonbackground=COLORS["panel_alt"], insertbackground=COLORS["text"],
                    selectbackground=COLORS["blue"], selectforeground=COLORS["white"],
                    highlightbackground=COLORS["border"], highlightcolor=COLORS["blue"],
                    relief="flat", borderwidth=1,
                )
            elif isinstance(widget, tk.Text):
                widget.configure(
                    background=COLORS["input"], foreground=COLORS["text"],
                    insertbackground=COLORS["text"], selectbackground=COLORS["blue"],
                    selectforeground=COLORS["white"], relief="flat", borderwidth=0,
                )
            style_children(widget)

    style_children(window)
