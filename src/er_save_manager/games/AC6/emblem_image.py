"""
AC6 emblem Image block: layer tree, preview rendering and picture conversion.

Image: u16 0, u16 layer count, then per layer u16 3, u16 1 and one node.
Node (20 bytes): u16 id, i16 x, i16 y, i16 scale x, i16 scale y, i16 angle
(degrees), u8 r, g, b, a (a 0-100), u16 gradient piece id (0 = none), u16 0.
id & 0x3FFF is the shape piece id (MENU_EmblemPiece_<id>), or 0x3F00 for a
group, whose node is followed by i32 child count and the child nodes. Bit
0x4000 is a per-shape flag. Positions and scales are 1/16 canvas units on a
256 unit canvas with the origin at its centre: scale 4096 spans the canvas.
"""

from __future__ import annotations

import io
import math
import sqlite3
import struct
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

GROUP = 0x3F00
FLAG = 0x4000
SQUARE = 100
# Most shapes one emblem holds, groups not counted (the game's own limit)
MAX_SHAPES = 128
UNITS = 16
CANVAS = 256 * UNITS
_NODE = struct.Struct("<HhhhhhBBBBHH")
_LAYER_TAG = struct.pack("<hh", 3, 1)
_PIECES = Path(__file__).parent / "data" / "ac6_emblem_pieces.db"


class EmblemImageError(ValueError):
    pass


@dataclass
class Node:
    piece: int
    x: int = 0
    y: int = 0
    scale_x: int = CANVAS
    scale_y: int = CANVAS
    angle: int = 0
    rgba: tuple[int, int, int, int] = (255, 255, 255, 100)
    gradient: int = 0
    flag: bool = False
    children: list[Node] = field(default_factory=list)
    pad: int = 0

    @property
    def is_group(self) -> bool:
        return self.piece == GROUP

    def count(self) -> int:
        """Shapes in this node, groups excluded."""
        if self.is_group:
            return sum(c.count() for c in self.children)
        return 1


def _read_node(data: bytes, pos: int) -> tuple[Node, int]:
    if pos + _NODE.size > len(data):
        raise EmblemImageError("emblem image ends inside a layer")
    raw_id, x, y, sx, sy, angle, r, g, b, a, gradient, pad = _NODE.unpack_from(
        data, pos
    )
    pos += _NODE.size
    node = Node(
        raw_id & 0x3FFF,
        x,
        y,
        sx,
        sy,
        angle,
        (r, g, b, a),
        gradient,
        bool(raw_id & FLAG),
        pad=pad,
    )
    if node.is_group:
        (count,) = struct.unpack_from("<i", data, pos)
        pos += 4
        if count < 0:
            raise EmblemImageError("negative group size")
        for _ in range(count):
            child, pos = _read_node(data, pos)
            node.children.append(child)
    return node, pos


def parse(data: bytes) -> list[Node]:
    zero, count = struct.unpack_from("<hh", data)
    if zero != 0 or count < 0:
        raise EmblemImageError("not an emblem image")
    pos, layers = 4, []
    for _ in range(count):
        if data[pos : pos + 4] != _LAYER_TAG:
            raise EmblemImageError(f"layer {len(layers)} has an unknown tag")
        node, pos = _read_node(data, pos + 4)
        layers.append(node)
    if pos != len(data):
        raise EmblemImageError("bytes left after the last layer")
    return layers


def _write_node(node: Node, out: bytearray) -> None:
    raw_id = node.piece | (FLAG if node.flag else 0)
    out += _NODE.pack(
        raw_id,
        node.x,
        node.y,
        node.scale_x,
        node.scale_y,
        node.angle,
        *node.rgba,
        node.gradient,
        node.pad,
    )
    if node.is_group:
        out += struct.pack("<i", len(node.children))
        for child in node.children:
            _write_node(child, out)


def build(layers: list[Node]) -> bytes:
    out = bytearray(struct.pack("<hh", 0, len(layers)))
    for node in layers:
        out += _LAYER_TAG
        _write_node(node, out)
    return bytes(out)


# Rendering


@cache
def _piece_db() -> sqlite3.Connection | None:
    if not _PIECES.exists():
        return None
    return sqlite3.connect(
        f"file:{_PIECES.as_posix()}?mode=ro", uri=True, check_same_thread=False
    )


@cache
def piece_mask(piece: int) -> Image.Image | None:
    """Coverage mask (mode L) of a shape piece, None when not shipped."""
    db = _piece_db()
    if db is None:
        return None
    row = db.execute("SELECT data FROM pieces WHERE piece_id = ?", (piece,)).fetchone()
    if row is None:
        return None
    return Image.open(io.BytesIO(row[0])).convert("L")


def piece_ids() -> list[int]:
    db = _piece_db()
    if db is None:
        return []
    return [r[0] for r in db.execute("SELECT piece_id FROM pieces ORDER BY piece_id")]


def _affine(node: Node) -> tuple[float, float, float, float, float, float]:
    """Node transform in canvas units: unit square (-0.5..0.5) to canvas."""
    rad = math.radians(node.angle)
    cos, sin = math.cos(rad), math.sin(rad)
    sx, sy = node.scale_x / UNITS, node.scale_y / UNITS
    return (cos * sx, -sin * sy, node.x / UNITS, sin * sx, cos * sy, node.y / UNITS)


def _compose(parent, child):
    a, b, c, d, e, f = parent
    g, h, i, j, k, m = child
    return (
        a * g + b * j,
        a * h + b * k,
        a * i + b * m + c,
        d * g + e * j,
        d * h + e * k,
        d * i + e * m + f,
    )


def _invert(t):
    a, b, c, d, e, f = t
    det = a * e - b * d
    if abs(det) < 1e-9:
        return None
    return (
        e / det,
        -b / det,
        (b * f - c * e) / det,
        -d / det,
        a / det,
        (c * d - a * f) / det,
    )


def _paint(canvas: Image.Image, node: Node, transform, tint) -> None:
    size = canvas.width
    scale = size / 256
    # Group scale is relative to the full canvas, so 4096 keeps children as is
    local = _affine(node)
    if node.is_group:
        group = (
            local[0] / 256,
            local[1] / 256,
            local[2],
            local[3] / 256,
            local[4] / 256,
            local[5],
        )
        rgba = tuple(
            t * v / 255 for t, v in zip(tint[:3], node.rgba[:3], strict=True)
        ) + (tint[3] * node.rgba[3] / 100,)
        for child in node.children:
            _paint(canvas, child, _compose(transform, group), rgba)
        return
    mask = piece_mask(node.piece)
    if mask is None:
        return
    unit = _compose(transform, local)
    w, h = mask.size
    # Texture pixel -> unit square -> canvas units -> output pixel
    tex = (1 / w, 0, -0.5, 0, 1 / h, -0.5)
    to_px = (scale, 0, 128 * scale, 0, scale, 128 * scale)
    full = _compose(to_px, _compose(unit, tex))
    inverse = _invert(full)
    if inverse is None:
        return
    cover = mask.transform(canvas.size, Image.AFFINE, inverse, Image.BILINEAR)
    if node.gradient:
        grad = piece_mask(node.gradient)
        if grad is not None:
            gw, gh = grad.size
            g_full = _compose(to_px, _compose(unit, (1 / gw, 0, -0.5, 0, 1 / gh, -0.5)))
            g_inv = _invert(g_full)
            if g_inv is not None:
                cover = ImageChops.multiply(
                    cover,
                    grad.transform(canvas.size, Image.AFFINE, g_inv, Image.BILINEAR),
                )
    r, g, b = (round(t * v / 255) for t, v in zip(tint[:3], node.rgba[:3], strict=True))
    alpha = tint[3] * node.rgba[3] / 100
    if alpha < 1:
        cover = cover.point(lambda v: round(v * alpha))
    layer = Image.new("RGBA", canvas.size, (r, g, b, 0))
    layer.putalpha(cover)
    canvas.alpha_composite(layer)


def render(layers: list[Node], size: int = 256) -> Image.Image:
    """Preview of the layers, first layer at the bottom."""
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    identity = (1, 0, 0, 0, 1, 0)
    for node in layers:
        _paint(canvas, node, identity, (255, 255, 255, 1.0))
    return canvas


def pieces_available() -> bool:
    return _piece_db() is not None


# Picture conversion

_PER_GROUP = 32
# Largest side of the picture the conversion reads
_READ = 1024
# Colour distance up to which a pixel is background, and the soft edge after it
TOLERANCE = 24
_SOFT = 48
# Side of the square around a pixel searched for the background and the subject
_RIM = 5
_WHITE = 240
# Versions made from the outlines of the picture, the second with shading
OUTLINES = frozenset(("outlines",))
SHADED = frozenset(("outlines", "shading"))
# Features of each version, None for all of emblem_fit, and its share of the time
_KINDS = ((None, 0.1), (SHADED, 0.5), (OUTLINES, 0.25), (frozenset(), 0.08))
# Share of the time up to the finishing touches
_ROUGH = 0.85
# Shapes up to which game symbols alone make up the picture
_FEW = 4
AUTO, KEEP, REMOVE_OUTSIDE, REMOVE_ALL = "auto", "keep", "outside", "all"


@dataclass
class Conversion:
    layers: list[Node]
    # Colour error left, comparable between versions of the same picture
    error: float = 0
    features: frozenset = frozenset()

    @property
    def shapes(self) -> int:
        return total_shapes(self.layers)


def total_shapes(layers: list[Node]) -> int:
    return sum(n.count() for n in layers)


def _border_colours(rgba: Image.Image) -> list[tuple[int, tuple]]:
    """(count, RGBA) of the pixels along the edge of the picture."""
    w, h = rgba.size
    border = Image.new("RGBA", (2 * (w + h), 1))
    x = 0
    for box in ((0, 0, w, 1), (0, h - 1, w, h)):
        border.paste(rgba.crop(box), (x, 0))
        x += w
    for box in ((0, 0, 1, h), (w - 1, 0, w, h)):
        border.paste(rgba.crop(box).transpose(Image.Transpose.ROTATE_90), (x, 0))
        x += h
    return border.getcolors(border.width)


def has_white_background(picture: Image.Image) -> bool:
    """Whether the picture sits on an opaque white or nearly white page."""
    colours = _border_colours(picture.convert("RGBA"))
    white = sum(n for n, c in colours if min(c) >= _WHITE)
    return white >= 0.98 * sum(n for n, _c in colours)


def _with_rim(cover: Image.Image, distance: Image.Image) -> Image.Image:
    """cover with the share of the subject in each pixel beside the removed
    background, from its distance to the background and that of the subject
    next to it."""
    beside = cover.point(lambda v: 0 if v else 255).filter(ImageFilter.MaxFilter(_RIM))
    subject = distance.filter(ImageFilter.MaxFilter(_RIM)).tobytes()
    far = distance.tobytes()
    out = bytearray(cover.tobytes())
    for at, near in enumerate(beside.tobytes()):
        if near and out[at]:
            out[at] = min(out[at], far[at] * 255 // max(1, subject[at]))
    return Image.frombytes("L", cover.size, bytes(out))


def _unmix(rgba: Image.Image, cover: Image.Image, colour) -> None:
    """Take the share of colour out of the soft pixels of cover."""
    pixels = rgba.load()
    for at, share in enumerate(cover.tobytes()):
        if 0 < share < 255:
            y, x = divmod(at, rgba.width)
            *rgb, alpha = pixels[x, y]
            clean = (
                max(0, min(255, round(b + (v - b) * 255 / share)))
                for v, b in zip(rgb, colour[:3], strict=True)
            )
            pixels[x, y] = (*clean, alpha)


def remove_background(
    picture: Image.Image, everywhere: bool, colour=None, tolerance: int = TOLERANCE
) -> Image.Image:
    """Clear colour, by default the most common one of the picture's border:
    only where it connects to the border, or everywhere. The rest is trimmed
    to its size."""
    rgba = picture.convert("RGBA")
    w, h = rgba.size
    if colour is None:
        colour = max(_border_colours(rgba))[1]
    if len(colour) == 3 or colour[3] >= 128:
        far = tolerance + _SOFT
        solid = Image.new("RGB", rgba.size, tuple(colour[:3]))
        red, green, blue = ImageChops.difference(rgba.convert("RGB"), solid).split()
        distance = ImageChops.lighter(ImageChops.lighter(red, green), blue)
        # Pixels that are transparent already count as background
        distance.paste(0, mask=rgba.getchannel("A").point(lambda v: 255 * (v < 128)))
        cover = distance.point(
            lambda v: max(0, min(255, round((v - tolerance) * 255 / _SOFT)))
        )
        if not everywhere:
            # One extra pixel around the picture joins all of its border
            near = Image.new("L", (w + 2, h + 2), 0)
            near.paste(distance.point(lambda v: 0 if v < far else 1), (1, 1))
            ImageDraw.floodfill(near, (0, 0), 2)
            inside = near.crop((1, 1, w + 1, h + 1)).point(
                lambda v: 0 if v == 2 else 255
            )
            cover = ImageChops.lighter(cover, inside)
        cover = _with_rim(cover, distance)
        _unmix(rgba, cover, colour)
        rgba.putalpha(ImageChops.multiply(cover, rgba.getchannel("A")))
    box = rgba.getchannel("A").point(lambda v: 255 if v >= 128 else 0).getbbox()
    if box is None:
        raise EmblemImageError("Nothing is left without the background.")
    return rgba.crop(box)


def _node(shape, rgb, gradient: int) -> Node:
    piece, cx, cy, w, h, angle = shape

    def scale(v: float) -> int:
        return max(1, min(0x7FFF, round(v * CANVAS)))

    return Node(
        piece,
        x=round(cx * CANVAS) - CANVAS // 2,
        y=round(cy * CANVAS) - CANVAS // 2,
        scale_x=scale(w),
        scale_y=scale(h),
        angle=round(angle),
        rgba=(*rgb, 100),
        gradient=gradient,
    )


def from_picture(
    picture: Image.Image,
    shapes: int = MAX_SHAPES,
    *,
    features=None,
    seed: int = 0,
    cancelled=None,
    progress=None,
    **background,
) -> Conversion | None:
    """Emblem of at most shapes shapes that approximates picture, painted
    bottom up in groups of _PER_GROUP. features limits what emblem_fit may
    use, progress gets the done share, 0-1, background are options of _square.
    With OUTLINES or SHADED as features, None for a picture that is not made of
    few areas."""
    square = _square(picture, **background)
    cancelled = cancelled or (lambda: False)
    progress = progress or (lambda share: None)
    first, rest = _parts(progress, _ROUGH)
    found = _entries(square, shapes, features, seed, cancelled, first)
    if found is None:
        return None
    entries, used = found
    if not _is_symbols(entries, used):
        entries = _touched(entries, square, shapes, seed, cancelled, rest)
    return _conversion(entries, square, used, cancelled)


def _square(
    picture, background: str = KEEP, colour=None, tolerance: int = TOLERANCE
) -> Image.Image:
    """picture as RGBA in the middle of a square, without its background."""
    rgba = picture.convert("RGBA")
    rgba.thumbnail((_READ, _READ), Image.LANCZOS)
    if background == AUTO:
        background = REMOVE_OUTSIDE if has_white_background(rgba) else KEEP
    if background != KEEP:
        rgba = remove_background(rgba, background == REMOVE_ALL, colour, tolerance)
    side = max(rgba.size)
    square = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    square.paste(rgba, ((side - rgba.width) // 2, (side - rgba.height) // 2))
    return square


def _entries(square, shapes: int, features, seed: int, cancelled, progress):
    """((shape, colour, gradient piece) entries, features used) or None."""
    from . import emblem_fit, emblem_outline

    if features in (OUTLINES, SHADED):
        found = emblem_outline.fit(
            square, shapes, seed, cancelled, progress, features == SHADED
        )
        return None if found is None else (found, features)
    if features is None:
        features = emblem_fit.FEATURES
    return emblem_fit.fit(square, shapes, seed, cancelled, progress, features)


def _parts(progress, share: float):
    """progress for a first part that takes share of the time, and the rest."""
    return (
        lambda v: progress(v * share),
        lambda v: progress(share + v * (1 - share)),
    )


def _is_symbols(entries, used) -> bool:
    """Whether game symbols alone make up the picture."""
    from .emblem_fit import SYMBOLS

    return SYMBOLS in used and len(entries) <= _FEW


def _touched(entries, square, shapes: int, seed: int, cancelled, progress):
    from . import emblem_touch

    return emblem_touch.touched(entries, square, shapes, seed, cancelled, progress)


def _conversion(entries, square, used, cancelled) -> Conversion:
    from . import emblem_touch

    layers = [_node(*s) for s in entries]
    if not layers and not cancelled():
        raise EmblemImageError("The picture has no visible shapes.")
    # Groups keep the layer list short, as in emblems the game writes
    groups = [layers[i : i + _PER_GROUP] for i in range(0, len(layers), _PER_GROUP)]
    return Conversion(
        [Node(GROUP, children=g) if len(g) > 1 else g[0] for g in groups],
        emblem_touch.measure(entries, square),
        used,
    )


def versions(
    picture: Image.Image,
    best=None,
    seed=0,
    progress=None,
    shapes: int = MAX_SHAPES,
    cancelled=None,
    **background,
):
    """Convert picture and yield each version closer than the ones before.
    Without best: a quick one with the features the picture calls for, one by
    its outlines, with shading if it has any, and where that is no closer, one
    without features. With best, a version from an earlier call: one more of
    its kind."""
    cancelled = cancelled or (lambda: False)
    square = _square(picture, **background)
    kinds = _KINDS if best is None else ((best.features, 1.0),)
    done = 0.0
    again = best is not None
    shaded = False
    # Entries of a version that has no finishing touches yet
    rough = None
    for index, (features, part) in enumerate(kinds):
        if index and features == best.features:
            # Without features to compare, another version is only luck
            break
        if features == OUTLINES and shaded:
            # The same areas, which shading did not bring close enough
            done += part
            continue

        def share(v: float, done=done, part=part) -> None:
            if progress:
                progress(done + v * part)

        first, rest = _parts(share, _ROUGH)
        made = _entries(square, shapes, features, seed + index, cancelled, first)
        done += part
        if cancelled():
            return
        if made is None:
            continue
        entries, used = made
        shaded = used == SHADED
        traced = used in (OUTLINES, SHADED)
        whole = _is_symbols(entries, used)
        if (traced or again) and not whole:
            entries = _touched(entries, square, shapes, seed + index, cancelled, rest)
        found = _conversion(entries, square, used, cancelled)
        if cancelled():
            return
        if best is None or found.error < best.error:
            best = found
            rough = None if traced or again else entries
            yield found
            if traced:
                return
        if whole:
            return
    if rough is not None:
        _, rest = _parts(progress or (lambda share: None), done)
        entries = _touched(rough, square, shapes, seed, cancelled, rest)
        found = _conversion(entries, square, best.features, cancelled)
        if not cancelled() and found.error < best.error:
            yield found
