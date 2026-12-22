"""
Drawn replacements for symbols the bundled Inter font lacks (U+2139 info,
U+2715 error cross) and for the support button heart, which Inter draws
off center. The fallback fonts differ per system, so these are images.
"""

from __future__ import annotations

from functools import cache

import customtkinter as ctk
from PIL import Image, ImageDraw, ImageFont

from er_save_manager.ui.utils import resource_path

INFO = "ℹ"
ERROR = "✕"
HEART = "♥"
# Glyphs ds.header and the message box draw as images
DRAWN = frozenset({INFO, ERROR})

_SCALE = 4  # drawn at 4x, shown at 2x for HiDPI


def _font(px: int) -> ImageFont.FreeTypeFont | None:
    path = resource_path("fonts", "Inter-Bold.ttf")
    return ImageFont.truetype(str(path), px) if path.exists() else None


def _centered_text(draw: ImageDraw.ImageDraw, s: int, text: str, px: int, fill) -> bool:
    """Draw text with its ink box centered in an s x s image."""
    font = _font(px)
    if font is None:
        return False
    x0, y0, x1, y1 = draw.textbbox((0, 0), text, font=font)
    draw.text(
        ((s - (x1 - x0)) / 2 - x0, (s - (y1 - y0)) / 2 - y0), text, font=font, fill=fill
    )
    return True


def _draw(symbol: str, size: int, color: str) -> Image.Image | None:
    s = size * _SCALE
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    if symbol == INFO:
        width = round(s * 0.09)
        draw.ellipse(
            (width / 2, width / 2, s - width / 2, s - width / 2),
            outline=color,
            width=width,
        )
        if not _centered_text(draw, s, "i", round(s * 0.6), color):
            return None
    elif symbol == ERROR:
        k, width = s * 0.24, round(s * 0.11)
        draw.line((k, k, s - k, s - k), fill=color, width=width)
        draw.line((k, s - k, s - k, k), fill=color, width=width)
    elif symbol == HEART:
        if not _centered_text(draw, s, HEART, s, color):
            return None
    else:
        return None
    return img.resize((size * 2, size * 2), Image.LANCZOS)


@cache
def image(symbol: str, size: int, color: tuple[str, str] | str) -> ctk.CTkImage | None:
    """CTkImage of symbol, size px square, color per appearance mode; None
    when the symbol has no drawing or the font file is missing."""
    light, dark = (color, color) if isinstance(color, str) else color
    light_img, dark_img = _draw(symbol, size, light), _draw(symbol, size, dark)
    if light_img is None or dark_img is None:
        return None
    return ctk.CTkImage(light_img, dark_img, size=(size, size))
