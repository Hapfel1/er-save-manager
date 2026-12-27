"""Accent colors shared by every window, as (light mode, dark mode) pairs.

Purple follows the CTk "lavender" theme loaded in gui.py, so explicit colors
match every default button, switch and checkbox. Brighter accents use
Catppuccin Blue (Latte, Mocha), which sits next to the lavender purple and is
already the toast's info color. Loadout Mode keeps Catppuccin Sky, so that
state stands apart from ordinary blue buttons.

Pairs work directly as CTk colors; tk and ttk widgets take one color per
mode, chosen with pick().
"""

from __future__ import annotations

import customtkinter as ctk

# Lavender theme button colors: light purple, purple, hover.
PURPLE = ("#B19CD9", "#9370DB")
PURPLE_HOVER = ("#9370DB", "#7A5DC7")
# Accent text, labels and borders on regular backgrounds.
PURPLE_TEXT = ("#7A5DC7", "#B19CD9")
# Selected cells, list rows and tree rows.
PURPLE_SELECT = ("#B19CD9", "#7A5DC7")
# Row hover and the selected card in a list of cards; dark enough in dark
# mode to keep white text crisp.
PURPLE_TINT = ("#D4C6EF", "#3B2F5C")
# Text on PURPLE fills. The lavender theme uses light text in both modes,
# which is faint on light purple, so light mode gets Mocha Base.
ON_PURPLE = ("#1E1E2E", "#DCE4EE")
# Disabled text on PURPLE fills: dark purple, contrast 3.0 (light) and 3.8
# (dark). The theme's gray74 / gray60 sit at 1.3 and cannot be read.
ON_PURPLE_DISABLED = ("#5E4E80", "#2E2448")

# Catppuccin Blue for highlighted actions: Frappe in light mode (as light as
# the lavender purple), Mocha in dark mode.
BLUE = ("#8CAAEE", "#89B4FA")
BLUE_HOVER = ("#7393DB", "#789EDC")
# Text on a BLUE fill (Mocha Base): both blues are light.
ON_BLUE = ("#1E1E2E", "#1E1E2E")
# Link and info text on regular backgrounds.
BLUE_TEXT = ("#1E66F5", "#89B4FA")
# Background of info boxes and tags.
BLUE_TINT = ("#CFDCF5", "#313953")

# Status text. Warnings are orange (Catppuccin Yellow and Peach are too faint
# on the light mode background); hints and other info use the accent purple.
# Green confirms and Red errors (Catppuccin Latte, Mocha).
WARNING_TEXT = ("#EA580C", "#FB923C")
# Background of warning banners, framed in WARNING_TEXT.
WARNING_TINT = ("#FDEBDD", "#3A2A1E")
# Buttons filled with WARNING_TEXT, and the text on them
WARNING_HOVER = ("#C2410C", "#F97316")
ON_WARNING = ("#1E1E2E", "#1E1E2E")
HINT_TEXT = PURPLE_TEXT
GREEN_TEXT = ("#40A02B", "#A6E3A1")
RED_TEXT = ("#D20F39", "#F38BA8")

# Catppuccin Sky (Latte, Mocha), Sapphire on hover: Loadout Mode.
SKY = ("#04A5E5", "#89DCEB")
SKY_HOVER = ("#209FB5", "#74C7EC")
ON_SKY = ("#1E1E2E", "#1E1E2E")

# Toast fills, readable with TOAST_TEXT in both modes.
TOAST_COLORS = {
    "success": "#B19CD9",  # lavender light purple
    "info": "#89B4FA",  # Catppuccin Mocha Blue
    "warning": "#F9E2AF",  # Catppuccin Mocha Yellow
    "error": "#F38BA8",  # Catppuccin Mocha Red
}
TOAST_TEXT = "#11111B"


def apply_theme_overrides() -> None:
    """Adjust the loaded CTk theme; call after set_default_color_theme and
    before any widget is created.

    Widgets filled with the theme purple get ON_PURPLE text (dark enough to
    read on light purple in light mode), and ON_PURPLE_DISABLED when
    disabled. The default font family becomes the one ui/fonts.register()
    loaded, if any.
    """
    from er_save_manager.ui import fonts

    theme = ctk.ThemeManager.theme
    for widget in ("CTkButton", "CTkSegmentedButton", "CTkOptionMenu"):
        if widget in theme:
            theme[widget]["text_color"] = list(ON_PURPLE)
            theme[widget]["text_color_disabled"] = list(ON_PURPLE_DISABLED)
    # load_theme keeps only the current platform's CTkFont entry
    if fonts.theme_family and "CTkFont" in theme:
        theme["CTkFont"]["family"] = fonts.theme_family


def pick(pair: tuple[str, str]) -> str:
    """The color of a (light, dark) pair for the current appearance mode."""
    return pair[1] if ctk.get_appearance_mode() == "Dark" else pair[0]
