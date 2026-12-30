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
import random
import sqlite3
import struct
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageStat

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


def _affine(node: Node) -> tuple[float, float, float, float, float, float]:
    """Node transform in canvas units: unit square (-0.5..0.5) to canvas."""
    import math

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

# Shape pieces the conversion uses, as outlines in the unit square (y down).
CIRCLE = 102
TRIANGLE = 106
_OUTLINES = {
    SQUARE: ((-0.5, -0.5), (0.5, -0.5), (0.5, 0.5), (-0.5, 0.5)),
    CIRCLE: tuple(
        (0.5 * math.cos(t * math.pi / 16), 0.5 * math.sin(t * math.pi / 16))
        for t in range(32)
    ),
    TRIANGLE: ((-0.5, -0.5), (-0.5, 0.5), (0.5, 0.5)),
}
_KINDS = (SQUARE, SQUARE, CIRCLE, TRIANGLE)
_WORK = 64
_TRIES = 60
_CLIMBS = 40
_MISSES = 6
_PER_GROUP = 32


@dataclass
class Conversion:
    layers: list[Node]

    @property
    def shapes(self) -> int:
        return total_shapes(self.layers)


def total_shapes(layers: list[Node]) -> int:
    return sum(n.count() for n in layers)


class _Fit:
    """Greedy shape fit on a _WORK px copy of the picture. Each step tries
    random shapes inside the opaque area, hill-climbs the best one and keeps
    it when it lowers the colour error; the colour is the mean of the
    picture under the shape. Covering a transparent pixel costs as much as
    the largest colour error."""

    def __init__(self, picture: Image.Image, seed: int) -> None:
        size = _WORK
        rgba = picture.convert("RGBA")
        side = max(rgba.size)
        square = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        square.paste(rgba, ((side - rgba.width) // 2, (side - rgba.height) // 2))
        small = square.resize((size, size), Image.LANCZOS)
        self.target = small.convert("RGB")
        self.opaque = small.getchannel("A").point(lambda v: 255 if v >= 128 else 0)
        self.clear = ImageChops.invert(self.opaque)
        self.has_clear = self.clear.getbbox() is not None
        self.error = Image.new("RGB", (size, size), (255, 255, 255))
        self.error.paste((0, 0, 0), mask=self.clear)
        self.points = [
            (x + 0.5, y + 0.5)
            for y in range(size)
            for x in range(size)
            if self.opaque.getpixel((x, y))
        ]
        box = self.opaque.getbbox() or (0, 0, size, size)
        self.span = max(box[2] - box[0], box[3] - box[1])
        self.rnd = random.Random(seed)

    def _mask(self, shape) -> Image.Image:
        kind, cx, cy, w, h, angle = shape
        rad = math.radians(angle)
        cos, sin = math.cos(rad), math.sin(rad)
        outline = [
            (cx + cos * w * u - sin * h * v, cy + sin * w * u + cos * h * v)
            for u, v in _OUTLINES[kind]
        ]
        mask = Image.new("L", (_WORK, _WORK), 0)
        ImageDraw.Draw(mask).polygon(outline, fill=255)
        return mask

    def score(self, shape):
        """(error removed, colour, mask) of painting shape now."""
        mask = self._mask(shape)
        inside = ImageChops.multiply(mask, self.opaque)
        stat = ImageStat.Stat(self.target, inside)
        if stat.count[0] == 0:
            return -1.0, None, mask
        rgb = tuple(round(v) for v in stat.mean)
        solid = Image.new("RGB", (_WORK, _WORK), rgb)
        after = sum(
            ImageStat.Stat(ImageChops.difference(self.target, solid), inside).sum
        )
        if self.has_clear:
            after += 765 * ImageStat.Stat(self.clear, mask).sum[0] / 255
        before = sum(ImageStat.Stat(self.error, mask).sum)
        return before - after, rgb, mask

    def paint(self, rgb, mask) -> None:
        solid = Image.new("RGB", (_WORK, _WORK), rgb)
        inside = ImageChops.multiply(mask, self.opaque)
        self.error.paste(ImageChops.difference(self.target, solid), mask=inside)
        if self.has_clear:
            self.error.paste(
                (255, 255, 255), mask=ImageChops.multiply(mask, self.clear)
            )

    def random_shape(self, progress: float):
        top = max(2.0, self.span * (1 - 0.85 * progress))
        rnd = self.rnd
        return [
            rnd.choice(_KINDS),
            *rnd.choice(self.points),
            rnd.uniform(1.5, top),
            rnd.uniform(1.5, top),
            rnd.randrange(360),
        ]

    def mutate(self, shape):
        shape = list(shape)
        rnd = self.rnd
        field_ = rnd.randrange(5)
        if field_ < 2:
            shape[1 + field_] += rnd.gauss(0, _WORK / 20)
        elif field_ < 4:
            shape[1 + field_] = max(1.0, shape[1 + field_] * rnd.uniform(0.7, 1.4))
        else:
            shape[5] = (shape[5] + rnd.randint(-20, 20)) % 360
        return shape


def _node(shape, rgb) -> Node:
    kind, cx, cy, w, h, angle = shape
    unit = 256 * UNITS / _WORK

    def scale(v: float) -> int:
        return max(1, min(0x7FFF, round(v * unit)))

    return Node(
        kind,
        x=round(cx * unit) - CANVAS // 2,
        y=round(cy * unit) - CANVAS // 2,
        scale_x=scale(w),
        scale_y=scale(h),
        angle=int(angle),
        rgba=(*rgb, 100),
    )


def from_picture(
    picture: Image.Image,
    shapes: int = MAX_SHAPES,
    *,
    seed: int = 0,
    cancelled=lambda: False,
) -> Conversion:
    """Emblem of at most shapes shapes that approximates picture, painted
    bottom up in groups of _PER_GROUP. An opaque picture starts with a full
    background square in its mean colour."""
    fit = _Fit(picture, seed)
    if not fit.points:
        raise EmblemImageError("The picture is fully transparent.")
    layers: list[Node] = []
    if not fit.has_clear:
        rgb = tuple(round(v) for v in ImageStat.Stat(fit.target).mean)
        whole = [SQUARE, _WORK / 2, _WORK / 2, _WORK, _WORK, 0]
        fit.paint(rgb, fit._mask(whole))
        layers.append(_node(whole, rgb))
    misses = 0
    while len(layers) < shapes and misses < _MISSES and not cancelled():
        progress = len(layers) / shapes
        (gain, rgb, mask), shape = max(
            (
                (fit.score(g), g)
                for g in (fit.random_shape(progress) for _ in range(_TRIES))
            ),
            key=lambda t: t[0][0],
        )
        for _ in range(_CLIMBS):
            other = fit.mutate(shape)
            result = fit.score(other)
            if result[0] > gain:
                shape, (gain, rgb, mask) = other, result
        if gain <= 0:
            misses += 1
            continue
        misses = 0
        fit.paint(rgb, mask)
        layers.append(_node(shape, rgb))
    # Groups keep the layer list short, as in emblems the game writes
    groups = [layers[i : i + _PER_GROUP] for i in range(0, len(layers), _PER_GROUP)]
    return Conversion([Node(GROUP, children=g) if len(g) > 1 else g[0] for g in groups])
