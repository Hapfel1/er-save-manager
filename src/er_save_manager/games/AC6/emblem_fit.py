"""
Picture to emblem shapes.

The picture is reduced to a small colour palette. Shapes are placed one by
one where the colour error is largest, then every shape is fitted again with
the others in place, and the ones that help least are moved elsewhere.
Where the picture calls for it, rings, mirrored halves, the game's letters and
symbols and gradient squares are used as well (FEATURES).

The error of each colour at each pixel is known up front, so scoring a shape is
a sum over its rows of precomputed running totals.
"""

from __future__ import annotations

import math
import random
from collections import deque
from functools import cache
from itertools import accumulate, chain
from operator import mul, sub

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from .emblem_image import piece_ids, piece_mask

SQUARE = 100
SQUARE_LINE = 101
CIRCLE = 102
RING = 103
ISOSCELES = 104
ISOSCELES_LINE = 105
TRIANGLE = 106
PENTAGON = 108
HEXAGON = 110
HEXAGON_LINE = 111
HALF_CIRCLE = 122
QUARTER_RING = 132
QUARTER_CIRCLE = 133
HALF_RING = 204

# Working sizes in pixels: search, then the last fit
SIZE = 128
FINE = 256
_COLOURS = 40
_MERGE = 14
_BLEND = 16
_FLAT = 8
_SEEDS = 60
_STARTS = 4
_CLIMBS = 110
_REFITS = 160
_POLISH = 100
_PASSES = 3
_MIRROR_PASSES = 3
# Error a shape has to remove per pixel of width and height, against slivers
_EDGE_COST = 20
# The same for details, where shapes are left over
_DETAIL_COST = 10
_THIN = 1.0
# Weight of covering transparent pixels in the search, which cannot be undone
_CLEAR_COST = 12
# Smallest area in pixels that gets a shape around it
_REGION = 60
# A pixel differs from its mirror image from this distance on, and the share
# of such pixels a symmetric picture may have
_ASYMMETRY = 90
_MIRROR_SHARE = 0.03
# Side of the masks compared with the game's symbols, the overlap needed, and the
# one from which a symbol is tried in its exact place
_GLYPH = 32
_ALIKE = 0.86
_TRIED = 0.78
# Gradient pieces, and the shapes a gradient background may take
_GRADIENTS = range(10000, 10162)
_BASE_SHAPES = 10
# Side of the grid gradients are compared on
_SIDE = 20
# Colour distance that still matches a gradient background, and the share of
# the picture that has to match it
_NEAR = 22
_SMOOTH = 0.35
_EVEN = 0.08
# Colour distances that still count as background, for each round of fitting
_CLOSER = (60, 32, 20)


def _arc(cx, cy, r, start, stop, steps):
    return tuple(
        (
            cx + r * math.cos(math.radians(start + (stop - start) * k / steps)),
            cy + r * math.sin(math.radians(start + (stop - start) * k / steps)),
        )
        for k in range(steps + 1)
    )


# Outlines in the unit square of the shape texture (y down), all convex
_OUTLINES = {
    SQUARE: ((-0.5, -0.5), (0.5, -0.5), (0.5, 0.5), (-0.5, 0.5)),
    ISOSCELES: ((0.0, -0.43), (0.5, 0.43), (-0.5, 0.43)),
    TRIANGLE: ((-0.5, -0.5), (-0.5, 0.5), (0.5, 0.5)),
    PENTAGON: ((0, -0.47), (0.5, -0.11), (0.31, 0.47), (-0.31, 0.47), (-0.5, -0.11)),
    HEXAGON: (
        (0, -0.5),
        (0.43, -0.25),
        (0.43, 0.25),
        (0, 0.5),
        (-0.43, 0.25),
        (-0.43, -0.25),
    ),
    HALF_CIRCLE: _arc(0, 0, 0.5, 0, 180, 14),
    QUARTER_CIRCLE: ((-0.5, -0.5), *_arc(-0.5, -0.5, 1.0, 0, 90, 9)),
}


def _scaled(points, share):
    return tuple((x * share, y * share) for x, y in points)


# Pieces with a hole: outline key and hole key. Keys below 0 are outlines
# without a piece of their own.
_HOLES = {
    SQUARE_LINE: (SQUARE, -SQUARE_LINE),
    RING: (CIRCLE, -RING),
    ISOSCELES_LINE: (ISOSCELES, -ISOSCELES_LINE),
    HEXAGON_LINE: (HEXAGON, -HEXAGON_LINE),
    QUARTER_RING: (QUARTER_CIRCLE, -QUARTER_RING),
    HALF_RING: (-HALF_CIRCLE, -HALF_RING),
}
_OUTLINES |= {
    -SQUARE_LINE: _scaled(_OUTLINES[SQUARE], 0.86),
    -RING: _arc(0, 0, 0.43, 0, 345, 23),
    -ISOSCELES_LINE: ((0.0, -0.29), (0.38, 0.367), (-0.38, 0.367)),
    -HEXAGON_LINE: _scaled(_OUTLINES[HEXAGON], 0.85),
    -QUARTER_RING: ((-0.5, -0.5), *_arc(-0.5, -0.5, 0.703, 0, 90, 9)),
    -HALF_CIRCLE: _arc(0, 0.25, 0.5, 180, 360, 14),
    -HALF_RING: _arc(0, 0.25, 0.36, 180, 360, 14),
}
_SOLID = (SQUARE, SQUARE, CIRCLE, TRIANGLE, ISOSCELES, HALF_CIRCLE, QUARTER_CIRCLE)
_KINDS = (*_SOLID, PENTAGON, HEXAGON)
_BASIC = {*_KINDS, *_HOLES}
# Pieces tried around a whole area
_OUTER = tuple(dict.fromkeys(_KINDS))
# Turn that maps the mirror image of a piece symmetric about its diagonal
# back onto the piece, with width and height swapped
_DIAGONAL = {TRIANGLE: -90, QUARTER_CIRCLE: 90, QUARTER_RING: 90}
# Pieces that look the same after a quarter turn, and so mirror at any
_QUARTER_TURN = (SQUARE, SQUARE_LINE, CIRCLE, RING)


def mirrored(shape, axis: float):
    """The shape reflected left to right at x = axis."""
    kind, cx, cy, w, h, angle = shape
    turn = _DIAGONAL.get(kind)
    if turn is None:
        return [kind, 2 * axis - cx, cy, w, h, -angle % 360]
    return [kind, 2 * axis - cx, cy, h, w, (turn - angle) % 360]


def spans(shape, size: int) -> tuple[int, list[tuple[float, float]]]:
    """First row and the (start, end) of each row the shape covers."""
    kind, cx, cy, w, h, angle = shape
    edge = size - 1e-6
    rad = math.radians(angle)
    cos, sin = math.cos(rad), math.sin(rad)
    out = []
    if kind == CIRCLE:
        rx, ry = w / 2, h / 2
        # Ellipse as x = cx + dy * slope +- half * sqrt(1 - (dy / top)^2)
        top = math.sqrt((rx * sin) ** 2 + (ry * cos) ** 2)
        if top <= 0:
            return 0, out
        slope = (rx * rx - ry * ry) * sin * cos / (top * top)
        half = rx * ry / top
        first = max(0, math.ceil(cy - top - 0.5))
        last = min(size - 1, math.floor(cy + top - 0.5))
        for y in range(first, last + 1):
            dy = y + 0.5 - cy
            reach = half * math.sqrt(max(0.0, 1 - (dy / top) ** 2))
            mid = cx + dy * slope
            a, b = mid - reach, mid + reach
            a = 0.0 if a < 0 else edge if a > edge else a
            b = a if b < a else edge if b > edge else b
            out.append((a, b))
        return first, out
    ax, bx, ay, by = cos * w, -sin * h, sin * w, cos * h
    points = [
        (cx + ax * u + bx * v, cy + ay * u + by * v - 0.5) for u, v in _OUTLINES[kind]
    ]
    ys = [p[1] for p in points]
    first = max(0, math.ceil(min(ys)))
    last = min(size - 1, math.floor(max(ys)))
    if last < first:
        return 0, out
    low = [1e9] * (last - first + 1)
    high = [-1e9] * (last - first + 1)
    px, py = points[-1]
    for qx, qy in points:
        if py < qy:
            x0, y0, x1, y1 = px, py, qx, qy
        else:
            x0, y0, x1, y1 = qx, qy, px, py
        px, py = qx, qy
        start = max(first, math.ceil(y0))
        stop = min(last, math.floor(y1))
        if stop < start:
            continue
        step = (x1 - x0) / (y1 - y0) if y1 > y0 else 0.0
        x = x0 + (start - y0) * step
        for i in range(start - first, stop - first + 1):
            if x < low[i]:
                low[i] = x
            if x > high[i]:
                high[i] = x
            x += step
    for a, b in zip(low, high, strict=True):
        a = 0.0 if a < 0 else edge if a > edge else a
        b = a if b < a else edge if b > edge else b
        out.append((a, b))
    return first, out


def palette(picture: Image.Image, alpha: Image.Image) -> list[tuple[int, int, int]]:
    """Main colours under alpha, most used first. A colour that makes up
    most of its cluster is kept exact, others are the cluster mean."""
    pixels = [
        p
        for p, a in zip(_pixels(picture.convert("RGB")), alpha.tobytes(), strict=True)
        if a >= 200
    ]
    if not pixels:
        return []
    strip = Image.new("RGB", (len(pixels), 1))
    strip.putdata(pixels)
    reduced = strip.quantize(_COLOURS, Image.Quantize.MEDIANCUT, kmeans=3)
    clusters: dict[int, dict[tuple, int]] = {}
    for index, p in zip(reduced.tobytes(), pixels, strict=True):
        cluster = clusters.setdefault(index, {})
        cluster[p] = cluster.get(p, 0) + 1
    found = []
    for cluster in clusters.values():
        total = sum(cluster.values())
        colour, count = max(cluster.items(), key=lambda t: t[1])
        if count * 2 < total:
            colour = tuple(
                round(sum(p[i] * n for p, n in cluster.items()) / total)
                for i in range(3)
            )
        found.append((total, colour))
    found.sort(reverse=True)
    kept: list[tuple[int, int, int]] = []
    for _total, colour in found:
        if all(
            max(abs(a - b) for a, b in zip(colour, k, strict=True)) > _MERGE
            for k in kept
        ):
            kept.append(colour)
    return _without_blends(picture, alpha, kept)


def _without_blends(picture, alpha, colours):
    """colours without those only found as the soft edge between two others."""
    rgb = picture.convert("RGB")
    strip = Image.new("P", (1, 1))
    strip.putpalette([v for c in colours for v in c])
    nearest = rgb.quantize(palette=strip, dither=Image.Dither.NONE)
    solid = alpha.point(lambda v: 255 if v >= 200 else 0)
    core = []
    for index in range(len(colours)):
        area = nearest.point(lambda v, i=index: 255 if v == i else 0, "L")
        area = ImageChops.multiply(area, solid)
        inside = area.filter(ImageFilter.MinFilter(3)).histogram()[255]
        core.append(inside / max(1, area.histogram()[255]))
    main = [c for c, share in zip(colours, core, strict=True) if share >= 0.1]
    if len(main) > _FLAT:
        # Shading has real colours in between
        return colours
    return [
        c
        for c, share in zip(colours, core, strict=True)
        if share >= 0.1 or not _between(c, main)
    ] or colours


def _between(colour, others) -> bool:
    """Whether colour lies on the line between two of the others."""
    for i, a in enumerate(others):
        for b in others[i + 1 :]:
            way = [q - p for p, q in zip(a, b, strict=True)]
            length = sum(v * v for v in way)
            if not length:
                continue
            at = sum((c - p) * v for c, p, v in zip(colour, a, way, strict=True))
            at /= length
            if 0 < at < 1 and all(
                abs(p + at * v - c) <= _BLEND
                for p, v, c in zip(a, way, colour, strict=True)
            ):
                return True
    return False


def _pixels(rgb: Image.Image) -> list[tuple[int, int, int]]:
    data = rgb.tobytes()
    return list(zip(data[::3], data[1::3], data[2::3], strict=True))


def _rows(img: Image.Image, size: int) -> list[bytes]:
    data = img.tobytes()
    return [data[y * size : (y + 1) * size] for y in range(size)]


class _Totals(dict):
    """Running totals by row, worked out when a row is first asked for."""

    def __init__(self, state, free, cost) -> None:
        super().__init__()
        self.state, self.free, self.cost = state, free, cost

    def __missing__(self, y: int) -> list[int]:
        gain = map(sub, self.state[y], self.cost[y])
        if self.free is not None:
            gain = map(mul, gain, self.free[y])
        row = self[y] = list(accumulate(gain, initial=0))
        return row


class Fit:
    """Shapes fitted to an RGBA picture of size x size pixels. A pixel
    without a shape costs the largest colour error, a shape over a transparent
    pixel clear_cost times that."""

    def __init__(
        self, picture, colours, seed=0, clear_cost=1, axis=None, base=None, outer=_OUTER
    ) -> None:
        self.colours = colours
        # With an axis only the part left of it is fitted and every shape
        # off the axis stands for itself and its mirror image
        self.axis = axis
        self.size = picture.width
        # An opaque picture keeps its first shape as a full background
        self.locked = 0
        self.rnd = random.Random(seed)
        rgb = picture.convert("RGB")
        alpha = picture.getchannel("A")
        full = Image.new("L", (self.size, self.size), 255)
        self.bare = _rows(alpha, self.size)
        self.alpha = self.bare
        if base is not None:
            # The shapes go on top of a finished opaque background
            diff = ImageChops.difference(rgb, base.resize(rgb.size, Image.BICUBIC))
            red, green, blue = diff.split()
            far = ImageChops.lighter(ImageChops.lighter(red, green), blue)
            far = far.point(lambda v: 255 if v > _NEAR else 0)
            diff = diff.convert("L", (0.6, 0.7, 0.5, 0))
            self.bare = _rows(ImageChops.multiply(diff, far), self.size)
        self.base = base
        self.outer = outer
        self.edge_cost = _EDGE_COST
        self.cost = []
        for colour in colours:
            diff = ImageChops.difference(rgb, Image.new("RGB", rgb.size, colour))
            diff = diff.convert("L", (0.6, 0.7, 0.5, 0))
            rows = _rows(Image.composite(diff, full, alpha), self.size)
            self.cost.append(
                [
                    [
                        v + (clear_cost - 1) * (255 - a)
                        for v, a in zip(*pair, strict=True)
                    ]
                    for pair in zip(rows, self.alpha, strict=True)
                ]
            )
        self.best = [
            bytes(
                min(range(len(colours)), key=column.__getitem__)
                for column in zip(*(c[y] for c in self.cost), strict=True)
            )
            for y in range(self.size)
        ]
        if axis is not None:
            half = math.ceil(axis)
            rest = [0] * (self.size - half)
            self.cost = [[[*row[:half], *rest] for row in c] for c in self.cost]
            self.bare = [[*row[:half], *rest] for row in self.bare]
        self.solid = [v >= 128 for v in chain.from_iterable(self.bare)]
        self.shapes: list[tuple[list, int]] = []
        self._stamps: dict[tuple, list] = {}
        self._runs: dict[tuple, list] = {}

    # State

    def _stamp(self, shape):
        """(row, start, end) runs of a piece drawn from its texture."""
        key = tuple(shape)
        if key not in self._stamps:
            drawn = _drawn(shape, (self.size, self.size))
            runs = []
            for y, row in enumerate(_rows(drawn, self.size)):
                start = None
                for x, v in enumerate((*row, 0)):
                    if v >= 128:
                        start = x if start is None else start
                    elif start is not None:
                        runs.append((y, start, x))
                        start = None
            self._stamps[key] = runs
        return self._stamps[key]

    def _single(self, shape) -> bool:
        """Whether the shape stands for itself alone."""
        kind, cx, _cy, _w, _h, angle = shape
        if kind not in _BASIC:
            return True
        return (
            cx == self.axis
            and kind not in _DIAGONAL
            and angle % (90 if kind in _QUARTER_TURN else 180) == 0
        )

    def used(self) -> int:
        """Shapes of the emblem, mirror images included."""
        if self.axis is None:
            return len(self.shapes)
        pairs = sum(not self._single(s) for s, _ in self.shapes[self.locked :])
        return len(self.shapes) + pairs

    def _spans(self, shape):
        """spans, folded onto the left of the axis."""
        y, rows = spans(shape, self.size)
        if self.axis is None:
            return y, rows
        axis, twice = self.axis, 2 * self.axis
        folded = []
        for a, b in rows:
            if b > axis:
                a, b = max(0.0, min(a, twice - b)), min(axis, twice - a)
            folded.append((a, b))
        return y, folded

    def _crosses(self, shape) -> bool:
        """A piece with a hole over the axis hides part of its mirror image."""
        if self.axis is None or self._single(shape):
            return False
        y, rows = spans([_HOLES[shape[0]][0], *shape[1:]], self.size)
        return any(a < self.axis < b for a, b in rows)

    def _pixels(self, shape) -> list[tuple[int, int, int]]:
        """(row, start, end) of the whole pixels the shape covers."""
        key = tuple(shape)
        runs = self._runs.get(key)
        if runs is None:
            if len(self._runs) > 4000:
                self._runs.clear()
            runs = self._runs[key] = list(self._cover(shape))
        return runs

    def _cover(self, shape):
        if shape[0] not in _BASIC:
            yield from self._stamp(shape)
            return
        hole = _HOLES.get(shape[0])
        gaps = {}
        if hole:
            y, rows = self._spans([hole[1], *shape[1:]])
            gaps = dict(enumerate(rows, y))
            shape = [hole[0], *shape[1:]]
        y, rows = self._spans(shape)
        for a, b in rows:
            a, b = int(a + 0.5), int(b + 0.5)
            if y in gaps:
                c, d = (int(v + 0.5) for v in gaps[y])
                if d > c:
                    if c > a:
                        yield y, a, c
                    a = d
            if b > a:
                yield y, a, b
            y += 1

    def _paint(self, state, shape, colour) -> None:
        cost = self.cost[colour]
        if shape[0] not in _BASIC:
            # A matched symbol is final, up to small differences at its edge
            for y, a, b in self._stamp(shape):
                for row, by in ((y - 1, 1), (y, 2), (y + 1, 1)):
                    if 0 <= row < self.size:
                        start, stop = max(0, a - by), min(self.size, b + by)
                        state[row][start:stop] = [0] * (stop - start)
            return
        for y, a, b in self._pixels(shape):
            state[y][a:b] = cost[y][a:b]

    def _state(self, count: int | None = None):
        """Error rows under the first count shapes, all by default."""
        state = [list(r) for r in self.bare]
        for shape, colour in self.shapes[:count]:
            self._paint(state, shape, colour)
        return state

    def _free(self, index: int):
        """Rows of 1 where the shapes above index leave the pixel free, None
        when index is the top shape."""
        if index == len(self.shapes) - 1:
            return None
        free = [bytearray(b"\1" * self.size) for _ in range(self.size)]
        for shape, _colour in self.shapes[index + 1 :]:
            for y, a, b in self._pixels(shape):
                free[y][a:b] = bytes(b - a)
        return free

    def error(self) -> int:
        return sum(map(sum, self._state()))

    def _totals(self, state, free, colour):
        """Running totals per row of the error that colour removes. state and
        free must not change while the result is in use."""
        return _Totals(state, free, self.cost[colour])

    def _gain(self, totals, shape) -> float:
        edges = self.edge_cost * (shape[3] + shape[4])
        hole = _HOLES.get(shape[0])
        if hole:
            if self._crosses(shape):
                return -math.inf
            rest = shape[1:]
            outer = self._sum(totals, [hole[0], *rest])
            return outer - self._sum(totals, [hole[1], *rest]) - edges
        return self._sum(totals, shape) - edges

    def _sum(self, totals, shape) -> float:
        y, rows = self._spans(shape)
        total = 0.0
        for a, b in rows:
            row = totals[y]
            i, j = int(a), int(b)
            total += (
                row[j]
                - row[i]
                + (b - j) * (row[j + 1] - row[j])
                - (a - i) * (row[i + 1] - row[i])
            )
            y += 1
        return total

    # Search

    def _mutate(self, shape, heat: float):
        other = self._change(shape, heat)
        if self.axis is not None:
            if self._single(shape):
                # A centred shape mostly stays centred
                if self.rnd.random() < 0.9:
                    other[1], other[5] = self.axis, shape[5]
            elif abs(other[1] - self.axis) < 6 and self.rnd.random() < 0.15:
                other[1], other[5] = self.axis, round(other[5] / 90) * 90 % 360
        return other

    def _change(self, shape, heat: float):
        kind, cx, cy, w, h, angle = shape
        rnd = self.rnd
        move = rnd.randrange(10)
        if move < 3:
            step = 0.4 + heat * 0.25 * min(w, h)
            cx += rnd.gauss(0, step)
            cy += rnd.gauss(0, step)
        elif move < 7:
            # One side moves, the opposite one stays
            rad = math.radians(angle)
            side = rnd.choice((-0.5, 0.5))
            if move < 5:
                new = min(400.0, max(_THIN, w + rnd.gauss(0, 0.5 + heat * 0.4 * w)))
                cx += side * (new - w) * math.cos(rad)
                cy += side * (new - w) * math.sin(rad)
                w = new
            else:
                new = min(400.0, max(_THIN, h + rnd.gauss(0, 0.5 + heat * 0.4 * h)))
                cx -= side * (new - h) * math.sin(rad)
                cy += side * (new - h) * math.cos(rad)
                h = new
        elif move < 9:
            angle = round(angle + rnd.gauss(0, 1 + 30 * heat)) % 360
        elif rnd.random() < 0.5:
            kind = rnd.choice(_KINDS)
        else:
            angle = rnd.choice((0, 90, 180, 270))
        return [kind, cx, cy, w, h, angle]

    def _climb(self, totals, shape, gain, steps, heat=1.0):
        for k in range(steps):
            other = self._mutate(shape, heat * (1 - k / steps) ** 2)
            result = self._gain(totals, other)
            if result > gain:
                shape, gain = other, result
        return gain, shape

    def _search(self, state, scale: float):
        """Best new shape on top of state: (gain, shape, colour)."""
        rnd = self.rnd
        # Nothing can repair a covered transparent pixel
        weights = list(accumulate(map(mul, chain.from_iterable(state), self.solid)))
        if not weights[-1]:
            return 0, None, 0
        by_colour: dict[int, list] = {}
        seeds = []
        for at in rnd.choices(
            range(self.size * self.size), cum_weights=weights, k=_SEEDS
        ):
            y, x = divmod(at, self.size)
            colour = self.best[y][x]
            if colour not in by_colour:
                if len(by_colour) >= _STARTS:
                    colour = rnd.choice(list(by_colour))
                else:
                    by_colour[colour] = self._totals(state, None, colour)
            size = self.size * scale
            shape = [
                rnd.choice(_KINDS),
                x + 0.5,
                y + 0.5,
                2 + size * rnd.random() ** 2,
                2 + size * rnd.random() ** 2,
                rnd.choice((0, 90, 180, 270, rnd.randrange(360))),
            ]
            seeds.append((self._gain(by_colour[colour], shape), shape, colour))
        seeds.sort(key=lambda s: -s[0])
        best = (0, None, 0)
        for gain, shape, colour in seeds[:_STARTS]:
            gain, shape = self._climb(by_colour[colour], shape, gain, _CLIMBS)
            if gain > best[0]:
                best = (gain, shape, colour)
        return best

    def _regions(self):
        """Connected areas of one palette colour as (filled size, colour,
        box, inner), largest first. inner has a 0 for each opaque pixel the
        area encloses, which later shapes cover, and a 1 elsewhere."""
        n = self.size + 2
        clear = -1
        grid = [clear] * (n * n)
        for y in range(self.size):
            for x in range(self.size):
                if self.alpha[y][x] >= 128:
                    grid[(y + 1) * n + x + 1] = self.best[y][x]
        seen = bytearray(n * n)
        found = []
        for start, colour in enumerate(grid):
            if colour == clear or seen[start]:
                continue
            seen[start] = 1
            area = [start]
            for at in area:
                for other in (at - 1, at + 1, at - n, at + n):
                    if grid[other] == colour and not seen[other]:
                        seen[other] = 1
                        area.append(other)
            if len(area) >= _REGION:
                found.append((colour, area))
        out = []
        for colour, area in found:
            # Everything not reached from the border around the area is inside
            state = bytearray(n * n)
            for at in area:
                state[at] = 1
            state[0] = 2
            queue = deque([0])
            while queue:
                at = queue.popleft()
                for other in (at - 1, at + 1, at - n, at + n):
                    if 0 <= other < n * n and not state[other]:
                        state[other] = 2
                        queue.append(other)
            ys = [at // n - 1 for at in area]
            xs = [at % n - 1 for at in area]
            box = (min(xs), min(ys), max(xs) + 1, max(ys) + 1)
            # No later shape can clear an enclosed transparent pixel
            inner = [
                bytes(
                    1 if state[at] or grid[at] == clear else 0
                    for at in range(y * n + 1, y * n + 1 + self.size)
                )
                for y in range(1, self.size + 1)
            ]
            out.append((n * n - state.count(2), colour, box, inner))
        out.sort(key=lambda r: -r[0])
        return out

    def _background(self) -> None:
        if self.base is not None or min(map(min, self.alpha)) < 255:
            return
        colours = range(len(self.colours))
        colour = min(colours, key=lambda c: sum(map(sum, self.cost[c])))
        middle = self.size / 2
        self.shapes.append(([SQUARE, middle, middle, self.size, self.size, 0], colour))
        self.locked = 1

    def _outlines(self, limit: int, stamps, cancelled) -> None:
        """One shape around each large area, outermost first."""
        state = self._state()
        stamped = [(self._box(shape), colour) for shape, colour in stamps]
        for _size, colour, box, inner in self._regions()[: max(1, limit // 5)]:
            if any(
                c == colour
                and all(abs(a - b) <= 2 for a, b in zip(box, at, strict=True))
                for at, c in stamped
            ):
                continue
            # A ring thicker than the piece takes several, one inside the other
            for _ in range(3):
                if cancelled():
                    return
                totals = self._totals(state, inner, colour)
                gain, shape = self._around(totals, box)
                if gain <= 0:
                    break
                self.shapes.append((shape, colour))
                if self.used() > limit:
                    self.shapes.pop()
                    return
                self._paint(state, shape, colour)
                if shape[0] not in _HOLES:
                    break

    def _box(self, shape):
        runs = self._stamp(shape)
        if not runs:
            return (0, 0, 0, 0)
        return (
            min(a for _y, a, _b in runs),
            runs[0][0],
            max(b for _y, _a, b in runs),
            runs[-1][0] + 1,
        )

    def _around(self, totals, box):
        """Best single shape for the area in box: (gain, shape)."""
        x0, y0, x1, y1 = box
        cx = (x0 + x1) / 2
        if self.axis is not None and abs(cx - self.axis) <= 2:
            cx = self.axis
        starts = []
        for kind in self.outer:
            for angle in (0, 45, 90, 180, 270):
                w, h = x1 - x0, y1 - y0
                if angle in (90, 270):
                    w, h = h, w
                shape = [kind, cx, (y0 + y1) / 2, w, h, angle]
                starts.append((self._gain(totals, shape), shape))
        starts.sort(key=lambda s: -s[0])
        return max(
            (self._climb(totals, s, g, _CLIMBS) for g, s in starts[:_STARTS]),
            key=lambda t: t[0],
        )

    def _refit(self, index: int, state, steps=_REFITS, heat=1.0, limit=0) -> float:
        """Fit one shape again in place, on the state of the shapes below it.
        Returns the error it removes."""
        shape, colour = self.shapes[index]
        if shape[0] not in _BASIC:
            return math.inf
        free = self._free(index)
        totals = self._totals(state, free, colour)
        gain = self._gain(totals, shape)
        area: dict[int, int] = {}
        for y, a, b in self._pixels(shape):
            for c in self.best[y][a:b:3]:
                area[c] = area.get(c, 0) + 1
        for other in sorted(area, key=area.get, reverse=True)[:2]:
            if other != colour:
                there = self._totals(state, free, other)
                value = self._gain(there, shape)
                if value > gain:
                    gain, colour, totals = value, other, there
        old = self.shapes[index]
        start = (shape, colour), gain
        gain, shape = self._climb(totals, shape, gain, steps, heat)
        self.shapes[index] = (shape, colour)
        if self.axis is not None and self.used() > limit > 0:
            # A centred shape became a pair the emblem has no room for
            self.shapes[index], gain = start if self._single(old[0]) else (old, gain)
        return gain

    def run(self, limit: int, stamps, cancelled, progress) -> None:
        """Place up to limit shapes. progress gets the done share, 0-1."""
        self._background()
        self._outlines(limit - len(stamps), stamps, cancelled)
        self.shapes += stamps
        state = self._state()
        misses = 0
        while self.used() < limit and misses < 4 and not cancelled():
            done = self.used() / limit
            gain, shape, colour = self._search(state, max(0.12, 1.3 * (1 - done) ** 2))
            if gain <= 0:
                misses += 1
                continue
            self.shapes.append((shape, colour))
            if self.used() > limit:
                self.shapes.pop()
                misses += 1
                continue
            self._paint(state, shape, colour)
            progress(0.3 * done)
        # Half a picture leaves time for more passes
        passes = _PASSES if self.axis is None else _PASSES + _MIRROR_PASSES
        for round_ in range(passes):
            gains = [math.inf] * self.locked
            state = self._state(self.locked)
            for index in range(self.locked, len(self.shapes)):
                if cancelled():
                    return
                gains.append(self._refit(index, state, limit=limit))
                self._paint(state, *self.shapes[index])
                share = (round_ + index / len(self.shapes)) / passes
                progress(0.3 + 0.4 * share)
            if round_ < passes - 1:
                self._relocate(gains, limit, cancelled)

    def _relocate(self, gains, limit: int, cancelled) -> None:
        """Replace the least useful shapes by better ones on top."""
        order = sorted(range(len(gains)), key=gains.__getitem__)
        weak = order[: max(1, len(order) // 4)]
        doomed = [
            self.shapes[i] for i in weak if i >= self.locked and gains[i] < math.inf
        ]
        for entry in doomed:
            if cancelled():
                return
            index = next(i for i, s in enumerate(self.shapes) if s is entry)
            before = self.error()
            old = self.shapes.pop(index)
            state = self._state()
            loss = sum(map(sum, state)) - before
            loss -= self.edge_cost * (old[0][3] + old[0][4])
            gain, shape, colour = self._search(state, 0.35)
            better = gain > max(0, loss)
            if better:
                self.shapes.append((shape, colour))
                if self.used() > limit:
                    self.shapes.pop()
                    better = False
            if not better and loss > 0:
                self.shapes.insert(index, old)
        self._fill(limit, 0.25, 3, cancelled)

    def _fill(self, limit: int, scale: float, tries: int, cancelled) -> None:
        """Add shapes on top while there is room, until tries searches in all
        find none that helps."""
        state = self._state()
        misses = 0
        while self.used() < limit and misses < tries and not cancelled():
            gain, shape, colour = self._search(state, scale)
            if gain > 0:
                self.shapes.append((shape, colour))
                if self.used() <= limit:
                    self._paint(state, shape, colour)
                    continue
                self.shapes.pop()
            misses += 1

    def polish(self, shapes, locked: int, limit: int, cancelled, progress) -> None:
        """Fit shapes found at another size again in small steps and drop
        those that no longer help."""
        self.shapes, self.locked = shapes, locked
        self._tidy(locked, limit, cancelled, lambda v: progress(0.7 + 0.15 * v))
        # Shapes left over go to details too small for the search
        first = len(self.shapes)
        self.edge_cost = _DETAIL_COST
        self._fill(limit, 0.12, 12, cancelled)
        if len(self.shapes) > first:
            self._tidy(locked, limit, cancelled, lambda v: progress(0.85 + 0.15 * v))

    def _tidy(self, index: int, limit: int, cancelled, progress) -> None:
        state = self._state(index)
        while index < len(self.shapes) and not cancelled():
            # Edges settle where the picture has them, and the shape still has
            # to earn its size
            cost, self.edge_cost = self.edge_cost, 0
            gain = self._refit(index, state, _POLISH, 0.08, limit)
            self.edge_cost = cost
            shape = self.shapes[index][0]
            if gain > cost * (shape[3] + shape[4]):
                self._paint(state, *self.shapes[index])
                index += 1
            else:
                del self.shapes[index]
            progress(index / max(1, len(self.shapes)))


def symmetry_axis(picture: Image.Image) -> float | None:
    """x of the line the picture mirrors at, in pixels, None without one."""
    size = picture.width
    flat = Image.new("RGBA", picture.size, picture.getpixel((0, 0))[:3] + (255,))
    ground = flat.convert("RGB")
    flat.alpha_composite(picture)
    alpha = picture.getchannel("A")
    layers = [flat.convert("RGB"), Image.merge("RGB", [alpha] * 3)]
    subject = ImageChops.lighter(
        ImageChops.difference(layers[0], ground).convert("L"),
        alpha if alpha.getextrema()[0] < 128 else Image.new("L", picture.size),
    ).point(lambda v: 255 if v > 40 else 0)
    box = subject.getbbox()
    if box is None:
        return None
    area = subject.histogram()[255]
    best = (1.0, 0.0)
    for shift in range(-3, 4):
        twice = box[0] + box[2] + shift
        wrong = Image.new("L", picture.size)
        for layer in layers:
            other = layer.transform(
                layer.size, Image.AFFINE, (-1, 0, twice, 0, 1, 0), Image.NEAREST
            )
            for band in ImageChops.difference(layer, other).split():
                wrong = ImageChops.lighter(wrong, band)
        # Pixels whose mirror image lies outside the picture do not count
        inside = (max(0, twice - size), 0, min(size, twice), size)
        off = sum(wrong.crop(inside).histogram()[_ASYMMETRY:])
        best = min(best, (off / area, twice / 2))
    return best[1] if best[0] <= _MIRROR_SHARE else None


@cache
def _glyphs():
    """(piece, box in its texture, bits, aspect) of the letters and symbols."""
    out = []
    for piece in piece_ids():
        if piece in _BASIC or 300 <= piece < 500 or piece >= _GRADIENTS.start:
            continue
        mask = piece_mask(piece).point(lambda v: 255 if v >= 128 else 0)
        box = mask.getbbox()
        if box and min(box[2] - box[0], box[3] - box[1]) >= 12:
            out.append((piece, box, _bits(mask, box), _aspect(box)))
    return out


def _aspect(box) -> float:
    return math.log((box[2] - box[0]) / (box[3] - box[1]))


def _bits(mask: Image.Image, box) -> int:
    small = mask.resize((_GLYPH, _GLYPH), Image.BOX, box)
    return int.from_bytes(small.convert("1", dither=Image.Dither.NONE).tobytes())


def symbols(fit: Fit) -> list[tuple[list, int]]:
    """Game letters and symbols that match an area, or all areas, of one
    colour in the picture of fit, as (shape, colour)."""
    size = fit.size
    solid = Image.frombytes("L", (size, size), b"".join(fit.alpha))
    best = Image.frombytes("L", (size, size), b"".join(fit.best))
    found = []
    for colour in range(len(fit.colours)):
        same = best.point(lambda v, c=colour: 255 if v == c else 0)
        same = ImageChops.multiply(same, solid).point(lambda v: 255 if v > 127 else 0)
        if same.getbbox() == (0, 0, size, size):
            # The background
            continue
        whole = _match(same, same.getbbox())
        if whole:
            found.append((whole, colour))
            continue
        for area in _areas(same):
            shape = _match(area, area.getbbox())
            if shape:
                found.append((shape, colour))
    return found


def _areas(mask: Image.Image):
    """Masks of the connected areas large enough to hold a letter."""
    left = mask.copy()
    for _ in range(80):
        row = left.tobytes().find(b"\xff")
        if row < 0:
            return
        ImageDraw.floodfill(left, (row % mask.width, row // mask.width), 1)
        area = left.point(lambda v: 255 if v == 1 else 0)
        left = left.point(lambda v: 0 if v == 1 else v)
        box = area.getbbox()
        if min(box[2] - box[0], box[3] - box[1]) >= 8:
            yield area


def _drawn(shape, size) -> Image.Image:
    """Texture of the upright piece of shape on a canvas of size."""
    piece, cx, cy, w, h, _angle = shape
    mask = piece_mask(piece)
    to_x, to_y = mask.width / w, mask.height / h
    matrix = (to_x, 0, (w / 2 - cx) * to_x, 0, to_y, (h / 2 - cy) * to_y)
    return mask.transform(size, Image.AFFINE, matrix, Image.BILINEAR)


def _aligned(mask: Image.Image, shape):
    """shape moved and resized by fractions of a pixel to cover mask best."""

    def off(candidate) -> int:
        drawn = _drawn(candidate, mask.size).point(lambda v: 255 if v >= 128 else 0)
        return ImageChops.difference(drawn, mask).histogram()[255]

    error = off(shape)
    for step in (2, 1, 0.5, 0.25):
        for _ in range(4):
            before = error
            for index in (1, 2, 3, 4):
                for change in (-step, step):
                    other = list(shape)
                    other[index] += change
                    value = off(other)
                    if value < error:
                        shape, error = other, value
            if error == before:
                break
    return shape


def _match(mask: Image.Image, box):
    """Shape of the piece that covers mask best, None when none is close."""
    if box is None or min(box[2] - box[0], box[3] - box[1]) < 8:
        return None
    bits, aspect = _bits(mask, box), _aspect(box)
    filled = bits.bit_count() / _GLYPH**2
    if filled > 0.72:
        # Nearly solid areas are what the basic shapes are for
        return None
    score, piece, inner = 0.0, 0, box
    for other, at, there, shape in _glyphs():
        if abs(shape - aspect) < 0.45:
            alike = (bits & there).bit_count() / (bits | there).bit_count()
            if alike > score:
                score, piece, inner = alike, other, at
    if score < _TRIED:
        return None
    side = piece_mask(piece).width
    w = (box[2] - box[0]) * side / (inner[2] - inner[0])
    h = (box[3] - box[1]) * side / (inner[3] - inner[1])
    cx = box[0] - inner[0] * w / side + w / 2
    cy = box[1] - inner[1] * h / side + h / 2
    shape = _aligned(mask, [piece, cx, cy, w, h, 0])
    if score < _ALIKE:
        drawn = _drawn(shape, mask.size).point(lambda v: 255 if v >= 128 else 0)
        both = ImageChops.darker(drawn, mask).histogram()[255]
        if both < _ALIKE * ImageChops.lighter(drawn, mask).histogram()[255]:
            return None
    return shape


@cache
def _gradient_masks() -> dict[int, list[float]]:
    return {
        g: [v / 255 for v in m.resize((_SIDE, _SIDE), Image.BOX).tobytes()]
        for g in _GRADIENTS
        if (m := piece_mask(g)) is not None
    }


def gradient_base(picture: Image.Image):
    """Full squares with gradients that match the smooth background of an
    opaque picture: (list of (gradient piece or 0, colour), rendered RGB),
    None when one flat colour does as well."""
    side = _SIDE
    if picture.getchannel("A").getextrema()[0] < 255:
        return None
    small = picture.convert("RGB").resize((side, side), Image.BOX)
    target = [list(band.tobytes()) for band in small.split()]
    masks = _gradient_masks()
    count = side * side
    colours = {c: n for n, c in small.getcolors(count)}
    flat = max(colours.values()) / count
    # One exact colour over a larger area is part of the subject
    weight = [0 if colours[c] > count * _EVEN else 1 for c in _pixels(small)]
    if sum(weight) < count * _SMOOTH:
        weight = [1] * count
    subject = [not w for w in weight]
    for close in _CLOSER:
        layers, now = _gradients(target, masks, weight)
        off = [
            max(abs(t[i] - n[i]) for t, n in zip(target, now, strict=True))
            for i in range(count)
        ]
        # What stands out is the subject, not the background
        weight = [
            1 if v <= close and not s else 0 for v, s in zip(off, subject, strict=True)
        ]
        if sum(weight) < count * _SMOOTH:
            limit = sorted(off)[int(count * _SMOOTH)]
            weight = [1 if v <= limit else 0 for v in off]
    near = sum(v <= _NEAR for v in off) / count
    first = [layers[0][1][k] for k in range(3)]
    plain = sum(
        max(abs(t[i] - c) for t, c in zip(target, first, strict=True)) <= _NEAR
        for i in range(count)
    )
    if near < _SMOOTH or near < max(plain / count, flat) + 0.2:
        return None
    image = Image.new("RGB", (128, 128), layers[0][1])
    for g, colour in layers[1:]:
        image.paste(colour, (0, 0), piece_mask(g).resize((128, 128)))
    return layers, image


def solved(rows):
    """Solution of linear equations given as rows with the right side last."""
    count = len(rows)
    rows = [list(row) for row in rows]
    for k in range(count):
        top = max(range(k, count), key=lambda i: abs(rows[i][k]))
        if abs(rows[top][k]) < 1e-12:
            return None
        rows[k], rows[top] = rows[top], rows[k]
        for i in range(count):
            if i != k:
                share = rows[i][k] / rows[k][k]
                rows[i] = [a - share * b for a, b in zip(rows[i], rows[k], strict=True)]
    return [rows[k][count] / rows[k][k] for k in range(count)]


def _gradients(target, masks, weight):
    """The last of _shadings."""
    *_, (_, layers, now) = _shadings(target, masks, weight)
    return layers, now


def _shadings(target, masks, weight):
    """Greedy gradient squares over the pixels with weight 1, as (error, layers,
    result) for each square added on a flat one."""

    def distance(state) -> float:
        return sum(
            sum(map(mul, weight, map(abs, map(sub, t, n))))
            for t, n in zip(target, state, strict=True)
        )

    # The flat colour below and the first gradient are found together
    best = None
    total = sum(weight)
    for g, mask in masks.items():
        used = list(map(mul, mask, weight))
        one, two = sum(used), sum(map(mul, used, mask))
        det = total * two - one * one
        if det < 1e-6:
            continue
        below, above, state = [], [], []
        for t in target:
            p, q = sum(map(mul, weight, t)), sum(map(mul, used, t))
            # Least squares for below * (1 - mask) + above * mask
            base = max(0, min(255, round((p * two - q * one) / det)))
            rise = (q - base * one) / two
            top = max(0, min(255, round(base + rise)))
            below.append(base)
            above.append(top)
            state.append([base + (top - base) * m for m in mask])
        value = distance(state)
        if best is None or value < best[0]:
            best = (value, g, tuple(below), tuple(above), state)
    if best is None:
        return
    error, g, below, above, now = best
    layers = [(0, below), (g, above)]
    yield error, layers[:], now
    while len(layers) < _BASE_SHAPES:
        best = None
        for g, mask in masks.items():
            used = list(map(mul, mask, weight))
            total = sum(map(mul, used, mask))
            if not total:
                continue
            colour, state = [], []
            for t, n in zip(target, now, strict=True):
                under = [v - v * m for v, m in zip(n, mask, strict=True)]
                c = sum(map(mul, used, map(sub, t, under))) / total
                c = max(0, min(255, round(c)))
                colour.append(c)
                state.append([u + c * m for u, m in zip(under, mask, strict=True)])
            value = distance(state)
            if best is None or value < best[0]:
                best = (value, g, tuple(colour), state)
        if best is None or best[0] > error * 0.97:
            break
        error, now = best[0], best[3]
        layers.append((best[1], best[2]))
        # All colours again, now that the gradients are known
        shares = [[1.0] * len(weight)]
        for g, _ in layers[1:]:
            mask = masks[g]
            shares = [
                [v - v * m for v, m in zip(row, mask, strict=True)] for row in shares
            ]
            shares.append(mask)
        used = [list(map(mul, row, weight)) for row in shares]
        table = [[sum(map(mul, one, other)) for other in shares] for one in used]
        solutions = [
            solved(
                [
                    [*row, sum(map(mul, one, t))]
                    for row, one in zip(table, used, strict=True)
                ]
            )
            for t in target
        ]
        if None in solutions:
            yield error, layers[:], now
            continue
        colours = [
            tuple(max(0, min(255, round(v))) for v in colour)
            for colour in zip(*solutions, strict=True)
        ]
        state = [
            [sum(map(mul, column, band)) for column in zip(*shares, strict=True)]
            for band in zip(*colours, strict=True)
        ]
        value = distance(state)
        if value < error:
            error, now = value, state
            layers = [(g, c) for (g, _), c in zip(layers, colours, strict=True)]
        yield error, layers[:], now


RINGS, MIRROR, SYMBOLS, GRADIENTS = "rings", "mirror", "symbols", "gradients"
FEATURES = frozenset((RINGS, MIRROR, SYMBOLS, GRADIENTS))


def fit(picture, limit: int, seed, cancelled, progress, use=FEATURES):
    """Fit at most limit shapes to a square RGBA picture. Returns (shape,
    colour, gradient piece) entries, bottom first, and the features used; a
    shape is (piece, centre x, centre y, width, height, angle) with lengths
    as shares of the picture. use names what is applied where the picture
    calls for it: rings, mirrored halves, letters and symbols, gradients."""
    fine = picture.resize((FINE, FINE), Image.LANCZOS)
    axis = symmetry_axis(fine) if MIRROR in use else None
    colours = palette(fine, fine.getchannel("A"))
    if not colours:
        return [], frozenset()
    stamps = symbols(Fit(fine, colours)) if SYMBOLS in use else []
    stamps = stamps[: limit // 2]
    # The half that is fitted has to be the wider one
    flipped = axis is not None and axis < FINE / 2
    if flipped and stamps:
        # Letters cannot be drawn mirrored
        axis, flipped = None, False
    if flipped:
        fine = fine.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        axis = FINE - axis
    layers, base = (gradient_base(fine) if GRADIENTS in use else None) or ([], None)
    limit -= len(layers)
    scale = FINE / SIZE

    def scaled(entries, by):
        return [([s[0], *(v * by for v in s[1:5]), s[5]], c) for s, c in entries]

    outer = (*_OUTER, *_HOLES) if RINGS in use else _OUTER
    small = fine.resize((SIZE, SIZE), Image.BOX)
    coarse = Fit(small, colours, seed, _CLEAR_COST, axis and axis / scale, base, outer)
    coarse.run(limit, scaled(stamps, 1 / scale), cancelled, progress)
    last = Fit(fine, colours, seed, axis=axis, base=base)
    last.polish(scaled(coarse.shapes, scale), coarse.locked, limit, cancelled, progress)
    out = []
    for index, (shape, colour) in enumerate(last.shapes):
        out.append((shape, colours[colour]))
        if axis is not None and index >= last.locked and not last._single(shape):
            out.append((mirrored(shape, axis), colours[colour]))
    if flipped:
        out = [(mirrored(shape, FINE / 2), colour) for shape, colour in out]
    whole = (SQUARE, 0.5, 0.5, 1.0, 1.0, 0)
    entries = [(whole, colour, gradient) for gradient, colour in layers]
    entries += [((s[0], *(v / FINE for v in s[1:5]), s[5]), c, 0) for s, c in out]
    found = {
        name
        for name, seen in (
            (MIRROR, axis is not None),
            (SYMBOLS, stamps),
            (GRADIENTS, layers),
            (RINGS, any(s[0] in _HOLES for s, _ in last.shapes)),
        )
        if seen
    }
    return entries, frozenset(found)
