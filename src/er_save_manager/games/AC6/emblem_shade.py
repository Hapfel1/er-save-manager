"""
Shading inside the areas of an emblem.

Areas that run into each other without an edge are joined before they are
traced. Each shape of a joined area then gets the colours of the picture below
it, as copies of itself that carry the game's gradients.
"""

from __future__ import annotations

import math
import random
from itertools import compress
from operator import mul

from PIL import Image, ImageChops, ImageFilter, ImageStat

# Pixels of the picture to both sides that are compared for an edge, the
# difference from which there is one, and the share of a border it takes. The ends
# of a border always meet the edge around both areas
_REACH = 1.5
_EDGE = 16
_SHARP = 0.4
# Least points of the grid the colours below a shape are read on that have to
# show for a gradient
_LEAST = 12
# Most gradients on a shape, and the colour error one has to remove
_MOST = 6
_GAIN = 400
# Gradients that fade out towards all sides, and the side of the picture glows
# are placed on, their first sizes and the moves that fit one
_GLOWS = (10096, 10097, 10098)
_SIZE = 128
_SIZES = (16, 32, 64, 100)
_STEPS = 160
# Colour error a glow has to remove
_WORTH = 3000


def _contrast(rgb: Image.Image, reach: int) -> Image.Image:
    """Largest colour difference across each pixel, sideways or up and down."""
    found = Image.new("L", rgb.size)
    for dx, dy in ((reach, 0), (0, reach)):
        one, other = rgb.copy(), rgb.copy()
        one.paste(rgb, (dx, dy))
        other.paste(rgb, (-dx, -dy))
        for band in ImageChops.difference(one, other).split():
            found = ImageChops.lighter(found, band)
    return found


def joined(rows, found, rgb: Image.Image, pixel: float, colours, fixed: int):
    """(rows, colours, indexes of the joined areas), where the areas of found
    that meet without an edge in the picture have one new index. Indexes from
    fixed on are left alone. None when all areas have edges."""
    size = len(rows)
    edge = _contrast(rgb, max(2, round(_REACH * pixel)))
    edge = edge.point(lambda v: 1 if v >= _EDGE else 0).tobytes()
    lines: list[list] = [[] for _ in range(size)]
    for k, (_, value, runs) in enumerate(found):
        if value < fixed:
            for y, a, b in runs:
                lines[y].append((a, b, k))
    # Pixels with an edge and all along the border of each pair of areas
    borders: dict[tuple, list] = {}

    def meet(one, other, total, count) -> None:
        pair = borders.setdefault((min(one, other), max(one, other)), [0, 0])
        pair[0] += total
        pair[1] += count

    above: list = []
    for y, line in enumerate(lines):
        line.sort()
        at = y * size
        for (_, end, one), (start, _, other) in zip(line, line[1:], strict=False):
            if end == start:
                meet(one, other, edge[at + end], 1)
        k = 0
        for a, b, one in line:
            while k < len(above) and above[k][1] <= a:
                k += 1
            j = k
            while j < len(above) and above[j][0] < b:
                if above[j][2] != one:
                    part = edge[at + max(a, above[j][0]) : at + min(b, above[j][1])]
                    meet(one, above[j][2], sum(part), len(part))
                j += 1
        above = line
    root = list(range(len(found)))

    def find(k: int) -> int:
        while root[k] != k:
            k = root[k]
        return k

    for (one, other), (total, count) in borders.items():
        if total < _SHARP * count:
            root[find(one)] = find(other)
    groups: dict[int, list[int]] = {}
    for k, (_, value, _) in enumerate(found):
        if value < fixed:
            groups.setdefault(find(k), []).append(k)
    colours, shaded = list(colours), set()
    rows = [bytearray(row) for row in rows]
    for group in groups.values():
        if len(group) < 2:
            continue
        index = len(colours)
        if index >= fixed:
            break
        total = sum(found[k][0] for k in group)
        colours.append(
            tuple(
                round(sum(found[k][0] * colours[found[k][1]][i] for k in group) / total)
                for i in range(3)
            )
        )
        shaded.add(index)
        for k in group:
            for y, a, b in found[k][2]:
                rows[y][a:b] = bytes([index]) * (b - a)
    return (rows, colours, shaded) if shaded else None


def _below(shape, picture: Image.Image, side: int, way) -> Image.Image:
    """The square of shape out of picture, side pixels wide."""
    _, cx, cy, w, h, angle = shape
    cos, sin = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    a, b, d, e = cos * w / side, -sin * h / side, sin * w / side, cos * h / side
    half = side / 2
    matrix = (a, b, cx - (a + b) * half, d, e, cy - (d + e) * half)
    return picture.transform((side, side), Image.AFFINE, matrix, way)


def shaded(entries, indexes, labels: Image.Image, rgb: Image.Image, limit: int):
    """(shape, colour, gradient piece) for the (shape, colour, index) entries,
    lengths in pixels of rgb. Shapes whose index is one of indexes get the
    colours of rgb where they show on the area labels has that index for, with
    gradients up to limit shapes."""
    from .emblem_fit import _SIDE, _gradient_masks, _shadings
    from .emblem_outline import drawn

    top = Image.new("L", rgb.size, 255)
    for k, (shape, _, _) in enumerate(entries):
        box, mask = drawn(shape, rgb.width)
        top.paste(k, box[:2], mask)
    masks = _gradient_masks()
    plain = []
    steps = []
    for k, (shape, colour, index) in enumerate(entries):
        plain.append([(shape, colour, 0)])
        if index not in indexes:
            continue
        shows = ImageChops.multiply(
            top.point(lambda v, k=k: 255 if v == k else 0),
            labels.point(lambda v, i=index: 255 if v == i else 0),
        )
        count = shows.histogram()[255]
        if not count:
            continue
        colour = tuple(round(v) for v in ImageStat.Stat(rgb, shows).mean)
        plain[k] = [(shape, colour, 0)]
        weight = [
            1 if v else 0 for v in _below(shape, shows, _SIDE, Image.NEAREST).tobytes()
        ]
        used = sum(weight)
        if used < _LEAST:
            continue
        bands = _below(shape, rgb, _SIDE, Image.BILINEAR).split()
        # Only what shows counts
        target = [list(compress(band.tobytes(), weight)) for band in bands]
        error = sum(
            abs(v - c) for band, c in zip(target, colour, strict=True) for v in band
        )
        if error * count / used < _GAIN:
            continue
        seen = {g: list(compress(mask, weight)) for g, mask in masks.items()}
        found = _shadings(target, seen, [1] * used)
        for n, (left, layers, _) in enumerate(found, 1):
            steps.append(((error - left) * count / used, k, n, layers))
            if n == _MOST:
                break
    # The gradients that remove the most error each
    done = dict.fromkeys(range(len(entries)), (0, 0.0))
    room = limit - len(entries)
    while room > 0:
        best = max(
            (
                ((gain - done[k][1]) / (n - done[k][0]), k, n, gain, layers)
                for gain, k, n, layers in steps
                if 0 < n - done[k][0] <= room
            ),
            key=lambda s: s[0],
            default=None,
        )
        if best is None or best[0] < _GAIN:
            break
        _, k, n, gain, layers = best
        room -= n - done[k][0]
        done[k] = n, gain
        shape = entries[k][0]
        plain[k] = [(shape, colour, gradient) for gradient, colour in layers]
    return [entry for part in plain for entry in part]


def glows(entries, within: Image.Image, picture: Image.Image, limit: int, seed: int):
    """entries, with lengths as shares of the picture, and soft round spots on
    top of them where the colours are off inside the mask within, up to limit
    shapes."""
    from .emblem_fit import CIRCLE
    from .emblem_outline import rendered, tinted

    rnd = random.Random(seed)
    size = (_SIZE, _SIZE)
    target = picture.resize(size, Image.BOX)
    # Nothing may be tinted where the picture is transparent
    clear = target.getchannel("A").point(lambda v: 255 if v < 128 else 0)
    target = target.convert("RGB")
    now = rendered(entries, _SIZE).convert("RGB")
    within = within.resize(size, Image.NEAREST)
    outside = ImageChops.invert(within)
    # The soft edge of the area is for its outline
    within = within.filter(ImageFilter.MinFilter(3))
    share = (512 / _SIZE) ** 2
    values = range(256)

    def off(image, box) -> int:
        wrong = ImageChops.difference(image, target.crop(box)).convert(
            "L", (0.6, 0.7, 0.5, 0)
        )
        return sum(map(mul, wrong.histogram(within.crop(box)), values))

    def gain(glow) -> float:
        shape, colour, gradient = glow
        box, mask = tinted(shape, gradient, _SIZE)
        part = now.crop(box)
        before = off(part, box)
        part.paste(colour, (0, 0), mask)
        value = before - off(part, box)
        for lost, cost in ((clear, 3), (outside, 1)):
            tint = ImageChops.multiply(mask, lost.crop(box)).histogram()
            value -= cost * sum(map(mul, tint, values))
        return value * share

    def moved(glow, heat: float):
        (kind, cx, cy, w, h, angle), colour, gradient = glow
        move = rnd.randrange(8)
        step = 0.5 + heat * 0.3 * min(w, h)
        if move < 2:
            cx, cy = cx + rnd.gauss(0, step), cy + rnd.gauss(0, step)
        elif move < 5:
            w = max(4.0, w + rnd.gauss(0, step)) if move != 3 else w
            h = max(4.0, h + rnd.gauss(0, step)) if move != 4 else h
        elif move == 5:
            angle = round(angle + rnd.gauss(0, 2 + 40 * heat)) % 360
        elif move == 6:
            colour = tuple(
                max(0, min(255, round(v + rnd.gauss(0, 3 + 40 * heat)))) for v in colour
            )
        else:
            gradient = rnd.choice(_GLOWS)
        return (kind, cx, cy, w, h, angle), colour, gradient

    entries = list(entries)
    misses = 0
    while len(entries) < limit and misses < 3:
        wrong = ImageChops.difference(now, target).convert("L", (0.6, 0.7, 0.5, 0))
        wrong = ImageChops.multiply(wrong, within).filter(ImageFilter.GaussianBlur(3))
        weights = [v * v for v in wrong.tobytes()]
        if not any(weights):
            break
        starts = []
        spots = [max(range(len(weights)), key=weights.__getitem__)]
        spots += rnd.choices(range(len(weights)), weights, k=5)
        for at in spots:
            y, x = divmod(at, _SIZE)
            is_, want = now.getpixel((x, y)), target.getpixel((x, y))
            # Past the colour wanted, as a glow is not fully opaque
            colour = tuple(
                max(0, min(255, round(a + 1.2 * (b - a))))
                for a, b in zip(is_, want, strict=True)
            )
            for side in _SIZES:
                glow = (CIRCLE, x + 0.5, y + 0.5, side, side, 0), colour, _GLOWS[1]
                starts.append((gain(glow), glow))
        starts.sort(key=lambda s: -s[0])
        best = (0.0, None)
        for value, glow in starts[:3]:
            for k in range(_STEPS):
                other = moved(glow, (1 - k / _STEPS) ** 2)
                found = gain(other)
                if found > value:
                    value, glow = found, other
            best = max(best, (value, glow), key=lambda b: b[0])
        if best[0] < _WORTH:
            misses += 1
            continue
        shape, colour, gradient = best[1]
        box, mask = tinted(shape, gradient, _SIZE)
        now.paste(colour, box[:2], mask)
        kind, *lengths, angle = shape
        shape = (kind, *(v / _SIZE for v in lengths), angle)
        entries.append((shape, colour, gradient))
    return entries
