"""
Flat pictures to emblem shapes by their outlines.

Each area of one colour is traced and filled on its own. Candidates are round
pieces on the curves of its outline, plain ones with one side on each straight
part, and where those leave it rough anything the game has that follows a
stroke. They reach the edge without passing it, and the one that fills most is
placed first. An area keeps versions with fewer shapes, from which the emblem is
put together within its limit. Areas painted later may be covered.
"""

from __future__ import annotations

import heapq
import math
import random
import zlib
from bisect import bisect_left
from functools import cache
from itertools import accumulate, groupby
from operator import mul

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageStat

from . import emblem_shade
from .emblem_image import piece_ids, piece_mask

# Side of the working canvas in pixels, and of the grid strokes are followed on
SIZE = 512
_GRID = 128
_CELL = SIZE // _GRID
# Worth of a pixel in the working picture, where 200 stands for 0: open at the
# edge, open inside, next to the edge outside, and further outside. _LOOSE is
# further outside for the first moves
_ZERO = 200
_RIM = _ZERO + 4
_OPEN = _ZERO + 1
_BESIDE = _ZERO - 3
_LOOSE = _ZERO - 5
_OUTSIDE = 0
# Values used besides 0, and their worth
_USED = slice(_ZERO - 20, _ZERO + 5)
_WORTH = [v - _ZERO for v in range(256)][_USED]
_DONE = [min(v, _ZERO) for v in range(256)]
_HALF = [0] * 128 + [255] * 128
_ONE = [0] + [1] * 255
_ANY = [0] + [255] * 255

# Most colours and areas, and the smallest area in pixels that is traced
_COLOURS = 10
_AREAS = 160
_AREA = 12
# Distance up to which two colours are shades of one
_SHADE = 45
# Side of the square that fits in no soft edge, and the blur against steps in
# the edges, in pixels of twice the size
_FRINGE = 7
_SMOOTH = 1.7
# The same and the least distance an outline is simplified by, in pixels of a
# picture that is enlarged
_SOFT = 0.25
_CLOSE = 0.1
# Most colours of a picture with stepped edges, and the distance in its pixels up
# to which steps are a straight line
_FEW = 24
_STEPS = 1.3
# Largest zoom for small areas, the room around them in pixels, and how much of
# the zoom goes into smoother outlines, as an exponent
_ZOOM = 2.5
_MARGIN = 24
_FINER = 0.8

# Gradient backgrounds: index of the pixels they show as they are, least jump in
# colour at the line where one ends, share of the picture one exact colour takes
# when it is no shading, and the distance up to which shading counts as background
_BASE = 254
# Index of pixels that belong to no area yet
_GAP = 253
_STEP_UP = 20
_EVEN = 0.01
_VAGUE = 80
# Share of the background that may be off by more than a shade. A dark photo is
# close to a gradient only on average
_SCENE = 0.05

# Distances in pixels the traced outline may be simplified by, finest first, and
# the shapes an outline takes per corner
_NEAR = (0.5, 0.8, 1.3, 2.1, 3.4)
_PER_CORNER = 0.3
# Distance in texture pixels a traced piece is simplified by, and the pixels
# that ImageDraw adds to the width and height of a polygon
_TRACE = 0.25
_DRAWN = 0.9
# The circle piece, and the size in pixels below which fewer points do for it
_CIRCLE = 102
_SMALL = 120
# Holes of the line pieces, the quarter ring and the half ring, as shares of the
# outside
_HOLE = 0.8632
_QUARTER = 0.7071
_HALF_HOLE = 0.363

# Distance in pixels a curve may be off, and the least it turns in radians
_ROUND = 0.8
_TURN = 0.6
# Depths tried for a piece on an edge, how far it may run on past a corner that
# opens inwards, and the loss from which larger ones are not tried
_DEPTHS = (2.5, 4, 6, 10, 15, 23, 35, 52, 80, 120, 180, 260)
_PAST = (3, 8, 16, 30)
_PAST_ALL = 2000
# Pieces on an edge whose depth is fitted exactly
_TUNED = 5
# Cost per pixel between an edge and a piece that only turns in whole degrees
_LEAN = 6
# Library pieces: step in degrees, comparison size, overlap needed, corners
_STEP = 12
_POSE = 40
_ALIKE = 0.5
_POINTS = 70
# Strokes followed in an area as large as all of them, and the moves that settle
# each shape of an area
_TRIES = 120
_SETTLED = 60
# Opening brackets, which are bent strips, with the depth of their bend per
# thickness, the thickest stroke they are tried on and the pixels between them
_BOWS = ((1946, 0.7), (1546, 1.0), (1146, 1.6), (1346, 2.4))
_BOW_THICK = 50
_BOW_STEP = 16
# Degrees a stroke may turn within its thickness
_CORNER = 35
# Share of the pixels that may differ from a letter
_LETTER = 0.06

# Least worth of a piece, and of one along a stroke as a share of the open edge
_LEAST = 14
_LONG = 0.06
# Flaws per pixel of outline up to which plain pieces will do, and the share of
# the picture from which the library is searched for an area
_CLEAN = 0.5
_LIBRARY = 0.02
# Least pixels a shape has to show for versions of an area with fewer shapes
_FEWER = (10, 25, 60, 140, 320)
# Flaws in pixels a shape has to be worth, among shapes that go on top of each
# other and between versions of an area
_PRICE = 25
_SEAM = 8
# Areas that may be fitted again, and the share of the shapes up to which that is
# done with more exact outlines
_REFITS = 8
_SPARE = 0.95
# Areas per shape from which a picture is crowded, and its areas that may be
# fitted again
_MANY = 0.5
_CROWDED = 40
# Share of the shapes for outlines where others are for shading
_TRACED = 0.75
_AROUND = ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1))


# Outlines


def _sum(counts) -> int:
    """Worth of pixels from their histogram."""
    return sum(map(mul, counts[_USED], _WORTH)) - _ZERO * counts[0]


def _shifted(mask, by: int, combine):
    for way in ((1, 0), (0, 1)):
        for _ in range(by):
            one, other = mask.copy(), mask.copy()
            one.paste(mask, way)
            other.paste(mask, (-way[0], -way[1]))
            mask = combine(mask, combine(one, other))
    return mask


def _shrunk(mask, by: int = 1):
    """mask without its outermost pixels. ImageFilter takes far longer."""
    return _shifted(mask, by, ImageChops.darker)


def _grown(mask, by: int = 1):
    return _shifted(mask, by, ImageChops.lighter)


def contours(mask: Image.Image) -> list[list[tuple[float, float]]]:
    """Closed outlines at the half covered line of an L mask, in pixels. The
    covered side is always the same side of the line."""
    w, h = mask.size
    wide = w + 4
    room = Image.new("L", (wide, h + 4))
    room.paste(mask, (2, 2))
    data = room.tobytes()
    padded = Image.new("L", (w + 2, h + 2))
    padded.paste(mask.point(_HALF), (1, 1))
    mixed = ImageChops.difference(_grown(padded), _shrunk(padded))
    # Marching squares: each cell links the points where its sides cross
    links: dict[tuple, tuple] = {}
    for index, edge in enumerate(mixed.tobytes()):
        if not edge:
            continue
        y, x = divmod(index, w + 2)
        x, y = x - 1, y - 1
        at = (y + 2) * wide + x + 2
        corners = (data[at], data[at + 1], data[at + wide + 1], data[at + wide])
        starts, stops = [], []
        for k, (key, flip) in enumerate(
            (((x, y, 0), 0), ((x + 1, y, 1), 0), ((x, y + 1, 0), 1), ((x, y, 1), 1))
        ):
            a, b = corners[k], corners[(k + 1) % 4]
            if (a >= 128) == (b >= 128):
                continue
            share = (127.5 - a) / (b - a)
            share = 1 - share if flip else share
            point = (
                key[0] + 0.5 + (0 if key[2] else share),
                key[1] + 0.5 + (share if key[2] else 0),
            )
            (starts if a >= 128 else stops).append((key, point))
        for (start, point), (stop, _) in zip(starts, stops, strict=True):
            links[start] = (stop, point)
    loops = []
    while links:
        key = next(iter(links))
        loop = []
        while key in links:
            key, point = links.pop(key)
            loop.append(point)
        if len(loop) > 8:
            loops.append(loop)
    return loops


def simplified(loop, near: float, sharp: bool = False):
    """A closed loop without the points closer than near to the line between
    the ones kept. sharp restores the corners."""
    count = len(loop)

    def sharpness(k: int) -> float:
        (ax, ay), (bx, by), (cx, cy) = loop[k - 5], loop[k], loop[(k + 5) % count]
        ux, uy, vx, vy = ax - bx, ay - by, cx - bx, cy - by
        return (ux * vx + uy * vy) / (math.hypot(ux, uy) * math.hypot(vx, vy) or 1)

    first = max(range(count), key=sharpness)
    loop = [*loop[first:], *loop[:first]]
    far = max(range(count), key=lambda k: math.dist(loop[0], loop[k]))
    loop.append(loop[0])
    kept = {0, far, count}
    todo = [(0, far), (far, count)]
    while todo:
        a, b = todo.pop()
        (ax, ay), (bx, by) = loop[a], loop[b]
        dx, dy = bx - ax, by - ay
        length = math.hypot(dx, dy) or 1e-9
        most, index = near, 0
        for k in range(a + 1, b):
            off = abs((loop[k][0] - ax) * dy - (loop[k][1] - ay) * dx) / length
            if off > most:
                most, index = off, k
        if index:
            kept.add(index)
            todo += [(a, index), (index, b)]
    kept = sorted(kept)
    corners = [loop[k] for k in kept][:-1]
    return _sharpened(loop, kept, corners) if sharp else corners


def _sharpened(loop, kept, corners):
    """corners moved to where the lines through the points between them meet,
    as tracing rounds them off."""
    count = len(corners)
    lines = [
        _line(loop[a + cut : b - cut + 1])
        for a, b in zip(kept, kept[1:], strict=False)
        for cut in (max(2, (b - a) // 10),)
    ]
    out = []
    skip = False
    for k, corner in enumerate(corners):
        if skip:
            skip = False
            continue
        one, two = lines[k - 1], lines[k]
        following = corners[(k + 1) % count]
        if one and not two and k + 1 < count and math.dist(corner, following) < 5:
            # A corner cut off by a short edge
            met = _meet(one, lines[(k + 1) % count])
            if met and max(math.dist(met, corner), math.dist(met, following)) < 5:
                out.append(met)
                skip = True
                continue
        met = _meet(one, two)
        if met and math.dist(met, corner) < 5:
            corner = met
        elif (one is None) != (two is None):
            # The foot on the one line there is
            x, y, ux, uy = one or two
            far = (corner[0] - x) * ux + (corner[1] - y) * uy
            corner = x + far * ux, y + far * uy
        out.append(corner)
    return out


def _line(points):
    """(x, y, direction x, direction y) of the line through points, None for
    too few to tell."""
    if len(points) < 5:
        return None
    mx = sum(x for x, _ in points) / len(points)
    my = sum(y for _, y in points) / len(points)
    xx = sum((x - mx) ** 2 for x, _ in points)
    yy = sum((y - my) ** 2 for _, y in points)
    xy = sum((x - mx) * (y - my) for x, y in points)
    turn = math.atan2(2 * xy, xx - yy) / 2
    return mx, my, math.cos(turn), math.sin(turn)


def _meet(one, two):
    """Point where two lines cross, None when they hardly do."""
    if not one or not two:
        return None
    ax, ay, ux, uy = one
    bx, by, vx, vy = two
    det = ux * vy - uy * vx
    if abs(det) < 0.1:
        return None
    far = ((bx - ax) * vy - (by - ay) * vx) / det
    return ax + far * ux, ay + far * uy


@cache
def _exact():
    """Outlines of the plain pieces, from their proportions."""
    from . import emblem_fit as ef

    def scaled(points, share):
        return tuple((x * share, y * share) for x, y in points)

    square = ef._OUTLINES[ef.SQUARE]
    isosceles = ((0, -0.432), (0.5, 0.432), (-0.5, 0.432))
    hexagon = ((0, -0.5), (0.4324, -0.25), (0.4324, 0.25))
    hexagon += tuple((-x, -y) for x, y in hexagon)
    circle = ef._arc(0, 0, 0.5, 0, 357.5, 143)
    quarter = ef._arc(-0.5, -0.5, 1, 0, 90, 60)
    half = ef._arc(0, 0.25, 0.5, 180, 360, 90)
    return {
        ef.SQUARE: (square,),
        ef.SQUARE_LINE: (square, scaled(square, _HOLE)),
        ef.CIRCLE: (circle,),
        ef.RING: (circle, scaled(circle, _HOLE)),
        ef.ISOSCELES: (isosceles,),
        ef.ISOSCELES_LINE: (
            isosceles,
            ((0, -0.2947), (0.3815, 0.364), (-0.3815, 0.364)),
        ),
        ef.TRIANGLE: (ef._OUTLINES[ef.TRIANGLE],),
        ef.HEXAGON: (hexagon,),
        ef.HEXAGON_LINE: (hexagon, scaled(hexagon, 0.8415)),
        ef.HALF_CIRCLE: (ef._arc(0, 0, 0.5, 0, 180, 90),),
        ef.QUARTER_CIRCLE: (((-0.5, -0.5), *quarter),),
        # A ring that is not closed has one outline around it
        ef.QUARTER_RING: ((*quarter, *ef._arc(-0.5, -0.5, _QUARTER, 90, 0, 60)),),
        ef.HALF_RING: ((*half, *ef._arc(0, 0.25, _HALF_HOLE, 360, 180, 90)),),
    }


@cache
def piece_outlines(piece: int) -> tuple[tuple[tuple[float, float], ...], ...]:
    """Outlines of a piece in its unit square. A hole follows its piece."""
    exact = _exact().get(piece)
    if exact:
        return exact
    mask = piece_mask(piece)
    return tuple(
        tuple((x / mask.width - 0.5, y / mask.height - 0.5) for x, y in points)
        for points in (simplified(loop, _TRACE) for loop in contours(mask))
    )


def drawn(shape, size: int = SIZE):
    """(box, mask) of the pixels a shape covers."""
    kind, cx, cy, w, h, angle = shape
    w, h = max(0.3, w - _DRAWN), max(0.3, h - _DRAWN)
    rad = math.radians(angle)
    cos, sin = math.cos(rad), math.sin(rad)
    ax, bx, ay, by = cos * w, -sin * h, sin * w, cos * h
    found = piece_outlines(kind)
    if kind == _CIRCLE and max(w, h) < _SMALL:
        found = (found[0][::3],)
    outlines = [
        [(cx + ax * u + bx * v, cy + ay * u + by * v) for u, v in outline]
        for outline in found
    ]
    xs = [x for outline in outlines for x, _y in outline]
    ys = [y for outline in outlines for _x, y in outline]
    x0, y0 = max(0, int(min(xs)) - 1), max(0, int(min(ys)) - 1)
    x1, y1 = min(size, int(max(xs)) + 2), min(size, int(max(ys)) + 2)
    if x1 <= x0 or y1 <= y0:
        # Outside the picture
        return (0, 0, 1, 1), Image.new("L", (1, 1))
    mask = Image.new("L", (x1 - x0, y1 - y0))
    if len(outlines) == 1:
        points = [(x - x0, y - y0) for x, y in outlines[0]]
        ImageDraw.Draw(mask).polygon(points, fill=255)
        return (x0, y0, x1, y1), mask
    # Areas inside an odd number of outlines are covered
    for outline in outlines:
        layer = Image.new("L", mask.size)
        ImageDraw.Draw(layer).polygon([(x - x0, y - y0) for x, y in outline], fill=255)
        mask = ImageChops.difference(mask, layer)
    return (x0, y0, x1, y1), mask


# Curves


def _conic(points, circle: bool):
    """(centre x, centre y, width, height, angle) of the circle or ellipse
    through points, None when they are not on one."""
    from .emblem_fit import solved

    count = len(points)
    mx = sum(x for x, _ in points) / count
    my = sum(y for _, y in points) / count
    far = max(math.hypot(x - mx, y - my) for x, y in points) or 1
    near = [((x - mx) / far, (y - my) / far) for x, y in points]
    xs, ys = [x for x, _ in near], [y for _, y in near]
    squares = [x * x for x in xs], [y * y for y in ys]
    columns = [xs, ys, [1] * count, [-a - b for a, b in zip(*squares, strict=True)]]
    if not circle:
        skew = [b - a for a, b in zip(*squares, strict=True)]
        columns = [list(map(mul, xs, ys)), skew, *columns]
    found = solved(
        [[sum(map(mul, one, other)) for other in columns] for one in columns[:-1]]
    )
    if found is None:
        return None
    # a x^2 + b x y + c y^2 + d x + e y + f = 0
    b, skew, d, e, f = (0, 0, *found) if circle else found
    a, c = 1 - skew, 1 + skew
    det = 4 * a * c - b * b
    if det <= 1e-6:
        return None
    x, y = (b * e - 2 * c * d) / det, (b * d - 2 * a * e) / det
    level = -(f + (d * x + e * y) / 2)
    turn = math.atan2(b, a - c) / 2
    cos, sin = math.cos(turn), math.sin(turn)
    first = a * cos * cos + b * cos * sin + c * sin * sin
    second = a + c - first
    if level <= 0 or first <= 0 or second <= 0:
        return None
    rx, ry = math.sqrt(level / first), math.sqrt(level / second)
    for px, py in near:
        u = ((px - x) * cos + (py - y) * sin) / rx
        v = ((py - y) * cos - (px - x) * sin) / ry
        if abs(math.hypot(u, v) - 1) * min(rx, ry) * far > _ROUND:
            return None
    return (
        mx + x * far,
        my + y * far,
        2 * rx * far,
        2 * ry * far,
        math.degrees(turn),
    )


def arcs(loop):
    """Longest stretches of a traced loop that follow a circle or an ellipse,
    as (length, circle, conic, first point, middle point, last point)."""
    count = len(loop)
    found = []
    step = max(8, count // 24)
    for circle in (True, False):
        for start in range(0, count, step):

            def along(length, start=start, circle=circle):
                few = min(length, 20)
                points = [loop[(start + k * length // few) % count] for k in range(few)]
                return _conic(points, circle)

            # A short stretch does not tell an ellipse, so the long ones first
            length, best = count, None
            while length >= 24:
                conic = along(length)
                if conic:
                    best = length, conic
                    break
                length = length * 2 // 3
            if best is None:
                continue
            low, high = length, min(count, length * 3 // 2)
            while high - low > max(4, low // 24):
                middle = (low + high) // 2
                conic = along(middle)
                if conic is None:
                    high = middle
                else:
                    low, best = middle, (middle, conic)
            length, conic = best
            # The turn of the stretch, from its length and the mean radius
            short, long = sorted(conic[2:4])
            if 4 * length / (short + long) < _TURN or long > 4 * SIZE:
                continue
            if short < 0.15 * long:
                continue
            found.append((length, circle, conic, start))
    found.sort(key=lambda f: -f[0])
    kept = []
    for length, circle, conic, start in found:
        middle = (start + length // 2) % count
        if any(
            circle == other[1]
            and abs((middle - at + count / 2) % count - count / 2) < 0.3 * other[0]
            for other, at in kept
        ):
            continue
        ends = (loop[start], loop[middle], loop[(start + length) % count])
        kept.append(((length, circle, conic, *ends), middle))
    return [k for k, _ in kept]


def _curved(arc):
    """Round pieces with one of their edges on the whole arc."""
    from .emblem_fit import (
        CIRCLE,
        HALF_CIRCLE,
        HALF_RING,
        QUARTER_CIRCLE,
        QUARTER_RING,
        RING,
    )

    _length, circle, (cx, cy, w, h, angle), *ends, convex = arc
    whole = round(angle) % 180
    if convex:
        yield [CIRCLE, cx, cy, w, h, whole]
        yield [RING, cx, cy, w, h, whole]
    else:
        yield [RING, cx, cy, w / _HOLE, h / _HOLE, whole]
    if circle:
        first, middle, last = (
            math.degrees(math.atan2(y - cy, x - cx)) for x, y in ends
        )
        if (middle - first) % 360 > 180:
            first, last = last, first
        turns = {
            90: (middle - 45, first, last - 90),
            180: (middle - 90, first, last - 180),
        }
    else:
        turns = {k: [angle + 90 * n for n in range(4)] for k in (90, 180)}
    for reach, kinds in (
        (90, ((QUARTER_CIRCLE, None), (QUARTER_RING, _QUARTER))),
        (180, ((HALF_CIRCLE, None), (HALF_RING, 2 * _HALF_HOLE))),
    ):
        for kind, hole in kinds:
            if not convex and hole is None:
                continue
            share = 1 if convex else 1 / hole
            for k, turn in enumerate(turns[reach]):
                turn = round(turn)
                a, b = w * share, h * share
                if not circle and k % 2:
                    a, b = b, a
                if reach == 90:
                    at, a, b = (a / 4, b / 4), a / 2, b / 2
                else:
                    at = (0, b / 4) if kind == HALF_RING else (0, 0)
                if kind == HALF_RING:
                    # Its arc is the upper half
                    turn += 180
                    at = (0, -b / 4)
                rad = math.radians(turn)
                cos, sin = math.cos(rad), math.sin(rad)
                x = cx + at[0] * cos - at[1] * sin
                y = cy + at[0] * sin + at[1] * cos
                yield [kind, x, y, a, b, turn % 360]


# Library


@cache
def _library():
    """(pieces as (piece, box in its texture, bits, aspect) by aspect, aspects)"""
    from .emblem_fit import _GRADIENTS, _aspect, _bits

    out = []
    for piece in piece_ids():
        if 300 <= piece < 500 or piece >= _GRADIENTS.start:
            continue
        mask = piece_mask(piece).point(_HALF)
        box = mask.getbbox()
        if box and min(box[2] - box[0], box[3] - box[1]) >= 4:
            out.append((piece, box, _bits(mask, box), _aspect(box)))
    out.sort(key=lambda p: p[3])
    return out, [p[3] for p in out]


def poses(mask: Image.Image, count: int, detailed: bool = False) -> list[list]:
    """Shapes of the count pieces that look most like mask, at any angle.
    detailed allows all pieces with holes and long outlines."""
    from .emblem_fit import _HOLES, _aspect, _bits

    left, top, right, bottom = mask.getbbox()
    # Enough pixels for the comparison, and few to turn
    scale = min(1.0, _POSE / max(right - left, bottom - top))
    w, h = (max(1, round(v * scale)) for v in (right - left, bottom - top))
    small = mask.resize((w, h), Image.BOX, (left, top, right, bottom))
    side = math.ceil(math.hypot(w, h)) + 2
    canvas = Image.new("L", (side, side))
    corner = (side - w) // 2, (side - h) // 2
    canvas.paste(small, corner)
    pieces, aspects = _library()
    best: dict[int, tuple] = {}
    for angle in range(0, 360, _STEP):
        turned = canvas.rotate(angle, Image.BILINEAR).point(_HALF)
        box = turned.getbbox()
        if box is None:
            continue
        bits, aspect = _bits(turned, box), _aspect(box)
        first = bisect_left(aspects, aspect - 0.5)
        last = bisect_left(aspects, aspect + 0.5)
        for piece, at, there, shape in pieces[first:last]:
            alike = (bits & there).bit_count() / ((bits | there).bit_count() or 1)
            if alike > _ALIKE:
                alike -= 0.15 * abs(shape - aspect)
                if alike > best.get(piece, (0,))[0]:
                    best[piece] = (alike, angle, box, at)
    out = []
    for piece, (_, angle, box, at) in sorted(best.items(), key=lambda b: -b[1][0]):
        outlines = piece_outlines(piece)
        if (
            not detailed
            and piece not in _HOLES
            and (len(outlines) > 1 or len(outlines[0]) > _POINTS and piece >= 200)
        ):
            continue
        texture = piece_mask(piece)
        w = (box[2] - box[0]) / scale * texture.width / (at[2] - at[0])
        h = (box[3] - box[1]) / scale * texture.height / (at[3] - at[1])
        x = (box[0] - side / 2) / scale + w / 2 - at[0] * w / texture.width
        y = (box[1] - side / 2) / scale + h / 2 - at[1] * h / texture.height
        cos, sin = math.cos(math.radians(angle)), math.sin(math.radians(angle))
        cx = left + (side / 2 - corner[0]) / scale + x * cos - y * sin
        cy = top + (side / 2 - corner[1]) / scale + x * sin + y * cos
        out.append([piece, cx, cy, w, h, angle])
        if len(out) == count:
            break
    return out


# Strokes


def _spread(inside, starts, limit):
    """Cells reached from starts within limit steps, each with the cell before
    it, and one of the last reached."""
    came = {start: start for start in starts}
    edge = list(starts)
    last = edge[0]
    for _ in range(int(limit)):
        following = []
        for here in edge:
            y, x = divmod(here, _GRID)
            for dy, dx in _AROUND:
                v, u = y + dy, x + dx
                there = v * _GRID + u
                if (
                    0 <= v < _GRID
                    and 0 <= u < _GRID
                    and there not in came
                    and inside[there]
                ):
                    came[there] = here
                    following.append(there)
        if not following:
            break
        edge = following
        last = edge[len(edge) // 2]
    return last, came


def _stroke(inside, at: int, reach: float) -> Image.Image | None:
    """Mask on the grid of the stroke through cell at, followed for about reach
    cells to both sides, up to the next corner."""
    first, _ = _spread(inside, [at], reach)
    second, came = _spread(inside, [first], 2 * reach)
    path = [second]
    while path[-1] != first:
        path.append(came[path[-1]])
    if len(path) < 6:
        return None
    y, x = divmod(path[len(path) // 2], _GRID)
    thick = _GRID
    for dy, dx in ((1, 0), (0, 1), (1, 1), (1, -1)):
        far = 0
        for sign in (1, -1):
            v, u = y, x
            while 0 <= v < _GRID and 0 <= u < _GRID and inside[v * _GRID + u]:
                v, u, far = v + sign * dy, u + sign * dx, far + 1
        thick = min(thick, far)
    path = _between_corners(path, at, max(4, thick))
    if thick > len(path):
        return None
    _, near = _spread(inside, path, thick)
    mask = bytearray(_GRID * _GRID)
    for index in near:
        mask[index] = 255
    return Image.frombytes("L", (_GRID, _GRID), bytes(mask))


def _between_corners(path, at: int, reach: int):
    """The part of path near cell at that lies between two corners."""
    points = [divmod(index, _GRID) for index in path]
    here = divmod(at, _GRID)
    middle = min(range(len(path)), key=lambda k: math.dist(points[k], here))
    turns = []
    for k in range(reach, len(path) - reach):
        (ay, ax), (by, bx), (cy, cx) = points[k - reach], points[k], points[k + reach]
        turn = math.atan2(cy - by, cx - bx) - math.atan2(by - ay, bx - ax)
        turns.append((abs((math.degrees(turn) + 180) % 360 - 180), k))
    start, stop = 0, len(path)
    for turn, k in turns:
        # Only the sharpest point of each corner counts
        if turn < _CORNER or any(
            t > turn for t, other in turns if abs(other - k) <= reach
        ):
            continue
        if k <= middle:
            start = max(start, k)
        else:
            stop = min(stop, k + 1)
    return path[start:stop]


# Pieces on an edge


def _on_edge(start, stop, inward, depth: float):
    """Plain pieces of a depth with one whole side from start to stop."""
    from .emblem_fit import ISOSCELES, SQUARE, TRIANGLE

    length = math.dist(start, stop)
    dx, dy = (stop[0] - start[0]) / length, (stop[1] - start[1]) / length
    nx, ny = inward
    mx, my = (start[0] + stop[0]) / 2, (start[1] + stop[1]) / 2
    along = math.degrees(math.atan2(dy, dx))
    yield [
        SQUARE,
        mx + nx * depth / 2,
        my + ny * depth / 2,
        length,
        depth,
        round(along) % 360,
    ]
    # Right angle at one end, the hypotenuse runs to the other
    for (ax, ay), sign in ((start, 1), (stop, -1)):
        ex, ey = dx * sign, dy * sign
        w, h, turn = length, depth, math.atan2(ey, ex)
        if abs(math.sin(turn) - nx) + abs(-math.cos(turn) - ny) > 1e-3:
            w, h, turn = depth, length, math.atan2(ny, nx)
        yield [
            TRIANGLE,
            ax + (ex * length + nx * depth) / 2,
            ay + (ey * length + ny * depth) / 2,
            w,
            h,
            round(math.degrees(turn)) % 360,
        ]
    # The texture leaves a margin above and below the triangle
    h = depth / 0.864
    yield [
        ISOSCELES,
        mx + nx * 0.432 * h,
        my + ny * 0.432 * h,
        length,
        h,
        round(math.degrees(math.atan2(nx, -ny))) % 360,
    ]
    # The longest side is the one that can have any angle, as the legs are not
    # bound to the edge
    lean = math.degrees(math.asin(min(1.0, 2 * depth / length))) / 2
    for share in (lean, 90 - lean):
        turn = round(along - share)
        share = math.radians(along - turn)
        if 0.01 < share < math.pi / 2 - 0.01:
            w, h = length * math.cos(share), length * math.sin(share)
            yield [TRIANGLE, mx, my, w, h, turn % 360]


class _Cover:
    """Pieces over one area. field holds the worth of each pixel."""

    def __init__(self, field, loose, seed: int) -> None:
        self.field = field
        self.loose = loose
        self.rnd = random.Random(seed)
        self.shapes: list[list] = []
        # Worth taken off shapes that lean away from their edge, which is too
        # little to show in the field
        self.fees: dict[tuple, float] = {}

    def _value(self, shape) -> float:
        return self.worth(self.field, shape) - self.fees.get(tuple(shape), 0)

    @staticmethod
    def worth(field, shape) -> float:
        share = field.width / SIZE
        if share < 1:
            shape = [shape[0], *(v * share for v in shape[1:5]), shape[5]]
        box, mask = drawn(shape, field.width)
        found = field.crop(box).histogram(mask)
        return _sum(found) / (share * share)

    def _moved(self, shape, heat: float):
        kind, cx, cy, w, h, angle = shape
        rnd = self.rnd
        move = rnd.randrange(9)
        if move < 3:
            step = 0.5 + heat * 0.25 * min(w, h)
            cx += rnd.gauss(0, step)
            cy += rnd.gauss(0, step)
        elif move < 7:
            # One side moves, the opposite one stays
            rad = math.radians(angle)
            side = rnd.choice((-0.5, 0.5))
            if move < 5:
                new = max(2.0, w + rnd.gauss(0, 0.7 + heat * 0.4 * w))
                cx += side * (new - w) * math.cos(rad)
                cy += side * (new - w) * math.sin(rad)
                w = new
            else:
                new = max(2.0, h + rnd.gauss(0, 0.7 + heat * 0.4 * h))
                cx -= side * (new - h) * math.sin(rad)
                cy += side * (new - h) * math.cos(rad)
                h = new
        else:
            angle = round(angle + rnd.gauss(0, 1 + 30 * heat)) % 360
        return [kind, cx, cy, min(w, 6 * SIZE), min(h, 6 * SIZE), angle]

    def climb(self, field, shape, steps: int, heat: float):
        """(worth, shape) after steps random moves that each improve it."""
        value = self.worth(field, shape)
        for k in range(steps):
            other = self._moved(shape, heat * (1 - k / steps) ** 2)
            found = self.worth(field, other)
            if found > value:
                value, shape = found, other
        return value, shape

    def take(self, pool, least: float) -> None:
        """Place the shapes of pool, (worth, shape), most worth first."""
        heap = [(-value, k, shape) for k, (value, shape) in enumerate(pool)]
        heapq.heapify(heap)
        while heap:
            _, k, shape = heapq.heappop(heap)
            value = self._value(shape)
            if value < least:
                continue
            if heap and -heap[0][0] > value + 0.5:
                # Others cover part of it by now
                heapq.heappush(heap, (-value, k, shape))
                continue
            self.shapes.append(shape)
            box, mask = drawn(shape)
            self.field.paste(self.field.crop(box).point(_DONE), box[:2], mask)

    def strokes(self, area, inside, open_cells, count: int, cancelled) -> list:
        """(worth, shape) of long pieces along strokes of the area."""
        masks = []
        best = min(16, 4 + count // 4)
        whole = area.resize((_GRID, _GRID), Image.BOX).point(_HALF)
        if whole.getbbox():
            masks.append(whole)
        weights = list(accumulate(open_cells))
        for at in self.rnd.choices(
            range(_GRID * _GRID),
            cum_weights=weights if weights[-1] else None,
            k=count if weights[-1] else 0,
        ):
            if inside[at]:
                mask = _stroke(inside, at, 4 + _GRID / 2 * self.rnd.random() ** 2)
                if mask:
                    masks.append(mask)
        pool = []
        for mask in masks:
            if cancelled():
                return []
            found = []
            for shape in poses(mask, 8):
                shape[1:5] = (v * _CELL for v in shape[1:5])
                found.append((self.worth(self.loose, shape), shape))
            found.sort(key=lambda p: -p[0])
            found = [self.climb(self.loose, s, 50, 0.3) for _, s in found[:4]]
            pool += [p for p in found if p[0] > 0]
        pool += self._rings(area)
        pool.sort(key=lambda p: -p[0])
        # Outside is off limits only in the end, or few would get past a bend
        pool = [self.climb(self.loose, s, 120, 0.15) for _, s in pool[:best]]
        pool = [self.climb(self.field, s, 120, 0.05) for _, s in pool]
        least = max(4 * _LEAST, _LONG * self.field.histogram()[_RIM])
        return [p for p in pool if p[0] > least]

    def rounded(self, loops) -> list:
        """(worth, shape) of round pieces that share a curve of the outline."""
        pool = []
        for loop in loops:
            count = len(loop)
            for arc in arcs(loop)[:12]:
                cx, cy = arc[2][:2]
                (x, y), at = arc[4], loop.index(arc[4])
                (ax, ay), (bx, by) = loop[at - 3], loop[(at + 3) % count]
                inward = (x - cx) * (by - ay) - (y - cy) * (bx - ax)
                found = []
                for shape in _curved((*arc, inward > 0)):
                    value = self.worth(self.field, shape)
                    if value > -4 * arc[0]:
                        found.append((value, shape))
                found.sort(key=lambda p: -p[0])
                found = [self.climb(self.field, s, 30, 0.01) for _, s in found[:2]]
                pool += [p for p in found if p[0] > 0]
        return pool

    def bows(self, loops, area) -> list:
        """(worth, shape) of brackets along curved strokes of the area."""
        data = area.tobytes()

        def inside(x: float, y: float) -> bool:
            x, y = int(x), int(y)
            return 0 <= x < SIZE and 0 <= y < SIZE and data[y * SIZE + x] > 127

        pool = []
        for loop in loops:
            count = len(loop)
            for at in range(0, count, _BOW_STEP):
                x, y = loop[at]
                (ax, ay), (bx, by) = loop[at - 4], loop[(at + 4) % count]
                size = math.dist((ax, ay), (bx, by))
                if not size:
                    continue
                inx, iny = (ay - by) / size, (bx - ax) / size
                thick = 1
                while thick < _BOW_THICK and inside(x + thick * inx, y + thick * iny):
                    thick += 1
                if thick in (1, _BOW_THICK):
                    continue
                found = []
                for kind, bend in _BOWS:
                    shape = self._bow(loop, at, kind, bend * thick, thick)
                    if shape:
                        found.append((self.worth(self.field, shape), shape))
                found.sort(key=lambda p: -p[0])
                found = [self.climb(self.field, s, 40, 0.01) for _, s in found[:2]]
                pool += [p for p in found if p[0] > 0]
        return pool

    @staticmethod
    def _bow(loop, at: int, kind: int, bend: float, thick: float):
        """The bracket around point at of a loop whose ends are bend behind it, None
        where the loop is too straight for it."""
        count = len(loop)
        x, y = loop[at]
        for reach in range(3, min(count // 3, SIZE // 2)):
            (ax, ay), (bx, by) = loop[at - reach], loop[(at + reach) % count]
            wide = math.dist((ax, ay), (bx, by))
            if wide < reach:
                return None
            inx, iny = (ay - by) / wide, (bx - ax) / wide
            deep = ((ax + bx) / 2 - x) * inx + ((ay + by) / 2 - y) * iny
            if deep < -1:
                return None
            if deep >= bend:
                break
        else:
            return None
        points = [p for outline in piece_outlines(kind) for p in outline]
        us, vs = [u for u, _ in points], [v for _, v in points]
        w, h = (deep + thick) / (max(us) - min(us)), wide / (max(vs) - min(vs))
        angle = round(math.degrees(math.atan2(iny, inx))) % 360
        # The bulge is on the left of the piece
        u, v = -min(us) * w, -(min(vs) + max(vs)) / 2 * h
        return [kind, x + inx * u - iny * v, y + iny * u + inx * v, w, h, angle]

    def _rings(self, area):
        """Pieces with a hole around the whole area, and inside those."""
        from .emblem_fit import _HOLES

        x0, y0, x1, y1 = area.getbbox()
        found = []
        for kind in _HOLES:
            for angle in (0, 90, 180, 270):
                w, h = x1 - x0, y1 - y0
                if angle % 180:
                    w, h = h, w
                for share in (1.0, 0.93, 0.87):
                    shape = [kind, (x0 + x1) / 2, (y0 + y1) / 2]
                    shape += [w * share, h * share, angle]
                    value = self.worth(self.loose, shape)
                    if value > 0:
                        found.append((value, shape))
        found.sort(key=lambda p: -p[0])
        return found[:6]

    def edges(self, loop) -> list:
        """(worth, shape) of plain pieces on the open edges of an outline."""
        from .emblem_fit import CIRCLE

        pool = []
        count = len(loop)
        for k in range(count):
            before, start, stop, after = (loop[(k + i) % count] for i in (-1, 0, 1, 2))
            length = math.dist(start, stop)
            if length < 1.5 or not self._is_open(start, stop, length):
                continue
            dx, dy = (stop[0] - start[0]) / length, (stop[1] - start[1]) / length
            inward = -dy, dx
            # Past a corner that opens inwards the line runs on in the area
            starts = _PAST if _bends_in(before, start, stop) else ()
            stops = _PAST if _bends_in(start, stop, after) else ()
            runs = {(0, 0), *((a, 0) for a in starts), *((0, b) for b in stops)}
            runs |= set(zip(starts, stops, strict=False))
            found = []
            for a, b in runs:
                found += self._deepest(
                    (start[0] - dx * a, start[1] - dy * a),
                    (stop[0] + dx * b, stop[1] + dy * b),
                    inward,
                )
            found.sort(key=lambda p: -p[0])
            found = [self._between_depths(p) for p in found[:_TUNED]]
            mx, my = (start[0] + stop[0]) / 2, (start[1] + stop[1]) / 2
            for r in _DEPTHS[1:]:
                shape = [CIRCLE, mx - dy * r, my + dx * r, 2 * r, 2 * r, 0]
                found.append((self.worth(self.field, shape), shape))
                if found[-1][0] < -_PAST_ALL:
                    break
            if not _bends_in(start, stop, after) and math.dist(stop, after) > 1:
                for shape in _in_corner(start, stop, after):
                    found.append((self.worth(self.field, shape), shape))
            found.sort(key=lambda p: -p[0])
            pool += [p for p in found[:3] if p[0] > 0]
        return pool

    def _is_open(self, start, stop, length: float) -> bool:
        """Whether part of the edge from start to stop is not covered yet."""
        xs, ys = (start[0], stop[0]), (start[1], stop[1])
        x0, y0 = max(0, int(min(xs)) - 4), max(0, int(min(ys)) - 4)
        x1, y1 = min(SIZE, int(max(xs)) + 5), min(SIZE, int(max(ys)) + 5)
        if x1 <= x0 or y1 <= y0:
            return False
        line = Image.new("L", (x1 - x0, y1 - y0))
        points = [(x - x0, y - y0) for x, y in (start, stop)]
        ImageDraw.Draw(line).line(points, fill=255, width=7)
        found = self.field.crop((x0, y0, x1, y1)).histogram(line)
        return found[_RIM] + found[_OPEN] >= max(3, 0.3 * length)

    def _deepest(self, start, stop, inward) -> list:
        """(worth, shape, number, depth, edge) of each plain piece on an edge at
        the best of the depths."""
        best: dict[int, tuple] = {}
        past: set[int] = set()
        length = math.dist(start, stop)
        # Plain pieces on the edge only turn in whole degrees
        lean = math.degrees(math.atan2(stop[1] - start[1], stop[0] - start[0]))
        lean = math.radians(abs(lean - round(lean))) * length * length / 4 * _LEAN
        for depth in _DEPTHS:
            if depth > 6 * length + 20:
                continue
            for k, shape in enumerate(_on_edge(start, stop, inward, depth)):
                if k in past:
                    continue
                if k < 4 and lean:
                    self.fees[tuple(shape)] = lean
                value = self._value(shape)
                if value > best.get(k, (0,))[0]:
                    best[k] = (value, shape, depth)
                elif value < -_PAST_ALL:
                    # Deeper ones reach even further outside
                    past.add(k)
        edge = (start, stop, inward, lean)
        return [(v, shape, k, depth, edge) for k, (v, shape, depth) in best.items()]

    def _between_depths(self, found):
        """(worth, shape) for the best depth near the one tried."""
        value, shape, k, depth, (start, stop, inward, lean) = found
        step = 0.3 * depth
        while step > 0.4:
            for deeper in (depth + step, depth - step):
                others = list(_on_edge(start, stop, inward, deeper))
                if k >= len(others):
                    continue
                other = others[k]
                if k < 4 and lean:
                    self.fees[tuple(other)] = lean
                worth = self._value(other)
                if worth > value:
                    value, shape, depth = worth, other, deeper
                    break
            step /= 2
        return value, shape

    def settle(self, full, steps: int) -> None:
        """Move each shape a little to where it does best beside the others.
        full is the field without any shape, at twice the size."""
        size = full.width
        layers = Image.new("L", full.size)
        masks = []
        doubled = [[s[0], *(2 * v for v in s[1:5]), s[5]] for s in self.shapes]
        for shape in doubled:
            box, mask = drawn(shape, size)
            one = mask.point(_ONE)
            layers.paste(ImageChops.add(layers.crop(box), one), box[:2])
            masks.append((box, one))
        for k, shape in enumerate(doubled):
            box, one = masks[k]
            layers.paste(ImageChops.subtract(layers.crop(box), one), box[:2])
            x0, y0, x1, y1 = box
            near = (
                max(0, x0 - 12),
                max(0, y0 - 12),
                min(size, x1 + 12),
                min(size, y1 + 12),
            )
            part = full.crop(near)
            covered = layers.crop(near).point(_ONE).point(lambda v: 255 * v)
            part.paste(part.point(_DONE), (0, 0), covered)
            value = self._settled(part, near, shape)
            for step in range(steps):
                other = self._moved(shape, 0.003)
                if step % 3 == 0:
                    other = self._wider(shape, self.rnd.choice((1, 2, -1)))
                found = self._settled(part, near, other)
                if found > value:
                    value, shape = found, other
            self.shapes[k] = [shape[0], *(v / 2 for v in shape[1:5]), shape[5]]
            box, mask = drawn(shape, size)
            one = mask.point(_ONE)
            layers.paste(ImageChops.add(layers.crop(box), one), box[:2])

    def _wider(self, shape, by: float):
        """shape with one side moved out by some pixels."""
        kind, cx, cy, w, h, angle = shape
        rad = math.radians(angle)
        side = self.rnd.choice((-0.5, 0.5))
        if self.rnd.random() < 0.5:
            by = max(by, 2 - w)
            cx, cy = cx + side * by * math.cos(rad), cy + side * by * math.sin(rad)
            return [kind, cx, cy, w + by, h, angle]
        by = max(by, 2 - h)
        cx, cy = cx - side * by * math.sin(rad), cy + side * by * math.cos(rad)
        return [kind, cx, cy, w, h + by, angle]

    @staticmethod
    def _settled(part, near, shape) -> float:
        """Worth of a shape on the part of a field that near is the box of."""
        (x0, y0, x1, y1), mask = drawn(shape, 2 * SIZE)
        left, top = near[:2]
        if x0 < left or y0 < top or x1 > near[2] or y1 > near[3]:
            return -math.inf
        box = (x0 - left, y0 - top, x1 - left, y1 - top)
        return _sum(part.crop(box).histogram(mask))

    def spots(self) -> list:
        """(worth, shape) for places no piece on an edge reached."""
        left = self.field.point(lambda v: 255 if v > _ZERO else 0)
        left = _grown(_shrunk(left))
        out = []
        data = left.tobytes()
        rows = [bytearray(data[y * SIZE : (y + 1) * SIZE]) for y in range(SIZE)]
        for _count, value, runs in _split(rows, _AREA):
            if not value:
                continue
            spot = Image.new("L", left.size)
            draw = ImageDraw.Draw(spot)
            for y, a, b in runs:
                draw.line((a, y, b - 1, y), fill=255)
            for shape in poses(spot, 3):
                # Small enough to grow into the spot
                shape[3:5] = (0.8 * v for v in shape[3:5])
                found = self.climb(self.field, shape, 60, 0.3)
                if found[0] > 0:
                    out.append(found)
        return out


def _in_corner(before, corner, after):
    """Triangles with two equal sides along both edges of a corner."""
    from .emblem_fit import ISOSCELES

    one, two = math.dist(before, corner), math.dist(corner, after)
    ax, ay = (before[0] - corner[0]) / one, (before[1] - corner[1]) / one
    bx, by = (after[0] - corner[0]) / two, (after[1] - corner[1]) / two
    half = math.acos(max(-1.0, min(1.0, ax * bx + ay * by))) / 2
    if not 0.05 < half < 1.4:
        return
    dx, dy = ax + bx, ay + by
    size = math.hypot(dx, dy)
    dx, dy = dx / size, dy / size
    turn = round(math.degrees(math.atan2(-dx, dy))) % 360
    for length in {min(one, two) * s for s in (1, 0.7, 0.45)} | {max(one, two)}:
        h = length * math.cos(half) / 0.864
        x, y = corner[0] + dx * 0.432 * h, corner[1] + dy * 0.432 * h
        yield [ISOSCELES, x, y, 2 * length * math.sin(half), h, turn]


def _bends_in(a, b, c) -> bool:
    return (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0]) < 0


def _flaws(shapes, need, free) -> int:
    """Pixels of need that shapes leave open and those they cover outside free.
    Further than a pixel from the edge they count more."""
    found = Image.new("L", need.size)
    for shape in shapes:
        box, mask = drawn([shape[0], *(2 * v for v in shape[1:5]), shape[5]], 2 * SIZE)
        found.paste(255, box[:2], mask)
    wrong = ImageChops.lighter(
        ImageChops.subtract(need, found), ImageChops.subtract(found, free)
    )
    deep = _shrunk(wrong)
    return wrong.histogram()[255] + 4 * deep.histogram()[255]


def _needed(shapes, wanted, least: int = 6):
    """(pixels only it covers, shape) of each shape that has enough of them, in
    order. wanted is a mask of the pixels that count."""
    layers = Image.new("L", wanted.size)
    masks = []
    for shape in shapes:
        box, mask = drawn(shape)
        one = mask.point(lambda v: 1 if v else 0)
        layers.paste(ImageChops.add(layers.crop(box), one), box[:2])
        masks.append((box, mask, one))
    alone = [0] * len(shapes)
    for k in sorted(range(len(shapes)), key=lambda k: shapes[k][3] * shapes[k][4]):
        box, mask, one = masks[k]
        only = layers.crop(box).point(lambda v: 255 if v == 1 else 0)
        only = ImageChops.multiply(ImageChops.multiply(only, mask), wanted.crop(box))
        alone[k] = only.histogram()[255]
        if alone[k] < least:
            layers.paste(ImageChops.subtract(layers.crop(box), one), box[:2])
            alone[k] = 0
    return [(n, shape) for n, shape in zip(alone, shapes, strict=True) if n]


def _nearest(picture, colours) -> Image.Image:
    """Index of the nearest of colours for each pixel of an RGB picture."""
    strip = Image.new("P", (1, 1))
    strip.putpalette([v for c in colours for v in c])
    near = picture.quantize(palette=strip, dither=Image.Dither.NONE)
    return Image.frombytes("L", near.size, near.tobytes())


def _without_fringes(large, found, picture, colours, pixel: float) -> list[bytearray]:
    """Rows of the indexes in large, where the areas of found that are only the
    soft edge between two others are shared out between those."""
    from .emblem_fit import _between

    side = max(_FRINGE, 2 * round(0.7 * pixel) + 1)

    for count, value, runs in found:
        if value == 255 or count > 60 * len(runs):
            continue
        ys = [y for y, _, _ in runs]
        box = (
            max(0, min(a for _, a, _ in runs) - 3),
            max(0, min(ys) - 3),
            min(large.width, max(b for _, _, b in runs) + 3),
            min(large.height, max(ys) + 4),
        )
        mask = Image.new("L", (box[2] - box[0], box[3] - box[1]))
        draw = ImageDraw.Draw(mask)
        for y, a, b in runs:
            draw.line((a - box[0], y - box[1], b - 1 - box[0], y - box[1]), fill=255)
        if mask.filter(ImageFilter.MinFilter(side)).getbbox():
            continue
        ring = ImageChops.subtract(_grown(mask), mask)
        part = large.crop(box)
        beside = part.histogram(ring)
        if value == _BASE:
            continue
        beside[value] = beside[255] = 0
        others = [k for k, n in enumerate(beside) if n * 10 > sum(beside)]
        if not others:
            continue
        shades = [colours[k] for k in others if k != _BASE]
        if _BASE in others:
            # The background has another colour everywhere
            under = ImageChops.multiply(
                ring, part.point(lambda v: 255 if v == _BASE else 0)
            )
            there = ImageStat.Stat(picture.crop(box), under).mean
            shades.append(tuple(round(v) for v in there))
        near = any(
            max(abs(a - b) for a, b in zip(colours[value], shade, strict=True))
            <= _SHADE
            for shade in shades
        )
        if near or _between(colours[value], shades):
            table = others + [0] * (256 - len(others))
            picked = _nearest(picture.crop(box), shades)
            part.paste(picked.point(table), (0, 0), mask)
            large.paste(part, box[:2])
    data, size = large.tobytes(), large.width
    return [bytearray(data[y * size : (y + 1) * size]) for y in range(size)]


def _without_steps(rows, pixel: float) -> list[bytearray]:
    """rows with straight lines where the edges follow the pixels, pixel wide,
    of an enlarged picture."""
    size = len(rows)
    found = _split(rows, _AREA)
    large = Image.new("L", (size, size), _GAP)
    # Areas on top of others last
    found.sort(key=lambda f: -f[0])
    for _, value, runs in found:
        mask = Image.new("L", large.size)
        draw = ImageDraw.Draw(mask)
        for y, a, b in runs:
            draw.line((a, y, b - 1, y), fill=255)
        smooth = Image.new("L", large.size)
        for loop in contours(mask):
            # A hole follows the area around it
            layer = Image.new("L", large.size)
            points = simplified(loop, _STEPS * pixel)
            ImageDraw.Draw(layer).polygon(points, fill=255)
            smooth = ImageChops.difference(smooth, layer)
        large.paste(value, (0, 0), smooth)
    data = large.tobytes()
    rows = [bytearray(data[y * size : (y + 1) * size]) for y in range(size)]
    # Gaps and specks join the areas beside them
    _split(rows, round(2 * pixel * pixel))
    return rows


def _distance(picture, other) -> Image.Image:
    """Largest difference of the three colour bands, as a mask."""
    bands = ImageChops.difference(picture.convert("RGB"), other).split()
    return ImageChops.lighter(ImageChops.lighter(bands[0], bands[1]), bands[2])


def _apart_from(picture, base) -> Image.Image:
    """Mask of the pixels of picture that are not like base, an RGBA picture.
    Shades in between may be further off than what has one even colour."""
    from .emblem_fit import _NEAR as CLOSE

    other = base.resize(picture.size, Image.NEAREST)
    off = _distance(picture, other.convert("RGB"))
    near = off.point(lambda v: 255 if v > CLOSE else 0)
    for colour in base.info["even"]:
        even = _distance(picture, Image.new("RGB", picture.size, colour))
        even = even.point(lambda v: 0 if v > _SHADE else 255)
        off = ImageChops.lighter(off, ImageChops.multiply(even, near))
    far = off.point(lambda v: 255 if v > _VAGUE else 0)
    return ImageChops.lighter(far, ImageChops.invert(other.getchannel("A")))


def _flat(large, colours, base) -> list[bytearray]:
    """Rows of the index of the nearest colour, _BASE where the picture is like
    the picture base, 255 where transparent."""
    size = large.width
    near = _nearest(large.convert("RGB"), colours)
    # Shades only found as a thin line beside a near colour are its soft edge
    table = list(range(256))
    counts = near.histogram()
    order = sorted(range(len(colours)), key=counts.__getitem__, reverse=True)
    for k, one in enumerate(order[1:], 1):
        same = near.point(lambda v, c=one: 255 if v == c else 0)
        core = _shrunk(same, 2).histogram()[255]
        if core * 10 > counts[one]:
            continue
        for other in order[:k]:
            pair = zip(colours[one], colours[other], strict=True)
            if max(abs(a - b) for a, b in pair) <= _SHADE:
                table[one] = table[other]
                break
    clear = Image.new("L", near.size, 255)
    solid = large.getchannel("A").point(_HALF)
    near = near.point(table)
    if base is not None:
        near.paste(_BASE, (0, 0), ImageChops.invert(_apart_from(large, base)))
    data = Image.composite(near, clear, solid).tobytes()
    return [bytearray(data[y * size : (y + 1) * size]) for y in range(size)]


def _split(rows: list[bytearray], least: int):
    """Connected areas of one index as (pixels, index, runs), runs being (row,
    start, end). Areas of less than least pixels join a neighbour in rows."""
    size = len(rows)
    runs: list[tuple[int, int, int, int]] = []
    root: list[int] = []

    def find(k: int) -> int:
        while root[k] != k:
            root[k] = root[root[k]]
            k = root[k]
        return k

    above: list[int] = []
    for y, row in enumerate(rows):
        here = []
        x = 0
        k = 0
        for value, group in groupby(row):
            end = x + len(list(group))
            index = len(runs)
            runs.append((y, x, end, value))
            root.append(index)
            here.append(index)
            while k < len(above) and runs[above[k]][2] <= x:
                k += 1
            at = k
            while at < len(above) and runs[above[at]][1] < end:
                if runs[above[at]][3] == value:
                    a, b = find(above[at]), find(index)
                    root[max(a, b)] = min(a, b)
                at += 1
            x = end
        above = here
    areas: dict[int, list] = {}
    for index, run in enumerate(runs):
        areas.setdefault(find(index), []).append(run)
    out = []
    for group in areas.values():
        count = sum(b - a for _y, a, b, _v in group)
        value = group[0][3]
        if count >= least and value != _GAP:
            out.append((count, value, [run[:3] for run in group]))
            continue
        beside: dict[int, int] = {}
        for y, a, b, _v in group:
            for other in (
                *(rows[y][a - 1 : a]),
                *(rows[y][b : b + 1]),
                *(rows[y - 1][a:b] if y else b""),
                *(rows[y + 1][a:b] if y + 1 < size else b""),
            ):
                if other != value:
                    beside[other] = beside.get(other, 0) + 1
        if beside:
            value = max(beside, key=beside.get)
            for y, a, b, _v in group:
                rows[y][a:b] = bytes([value]) * (b - a)
    return out


def _letter(area: Image.Image):
    """Shape of the game's letter or symbol that is this very area, or None."""
    from .emblem_fit import _match

    shape = _match(area, area.getbbox())
    if shape is None:
        return None
    box, mask = drawn(shape)
    image = Image.new("L", area.size)
    image.paste(mask, box[:2])
    off = ImageChops.difference(image, area).histogram()[255]
    return shape if off < _LETTER * area.histogram()[255] else None


def cover(
    picture,
    colours,
    limit: int,
    seed: int,
    cancelled,
    progress,
    base=None,
    shading=False,
):
    """At most limit shapes over the areas of colours in a square RGBA
    picture, as (shape, colour, gradient piece) with lengths as shares of the
    picture: the one under everything, if any, and the rest.
    None for a picture with too many areas or too much detail. base is what the
    picture is painted on, if anything. With shading, areas that run into each
    other are one, and None for a picture without any."""
    from .emblem_fit import SQUARE

    if not 0 < len(colours) <= _COLOURS:
        return None
    pixel = 2 * SIZE / picture.width
    stepped = pixel > 2 and picture.getcolors(_FEW) is not None
    way = Image.NEAREST if stepped else Image.LANCZOS
    full = picture.resize((2 * SIZE, 2 * SIZE), way)
    rows = _flat(full, colours, base)
    if stepped:
        rows = _without_steps(rows, pixel)
    for step in range(3):
        # Again once specks and soft edges have joined their neighbours
        found = _split(rows, 4 * _AREA)
        large = Image.frombytes("L", full.size, b"".join(rows))
        if step == 1:
            rows = _without_fringes(large, found, full.convert("RGB"), colours, pixel)
    shaded: set[int] = set()
    room = limit
    if shading:
        rgb = full.convert("RGB")
        found = emblem_shade.joined(rows, found, rgb, pixel, colours, _GAP)
        if found is None:
            return None
        rows, colours, shaded = found
        found = _split(rows, 4 * _AREA)
        large = Image.frombytes("L", full.size, b"".join(rows))
    state = Image.new("L", large.size, 255)
    ground = []
    counts = large.histogram()
    if not counts[255] and (base is None or base.getextrema()[3][0] < 255):
        main = max(range(len(colours)), key=counts.__getitem__)
        ground.append(([SQUARE, SIZE / 2, SIZE / 2, SIZE, SIZE, 0], main))
        state.paste(main, (0, 0, *state.size))
    if base is not None:
        box = base.getchannel("A").getbbox()
        share = state.width // base.width
        state.paste(_BASE, tuple(v * share for v in box))
    found = [f for f in found if f[1] < _BASE]
    if len(found) > _AREAS:
        return None
    areas = []
    for count, colour, runs in found:
        mask = Image.new("L", large.size)
        draw = ImageDraw.Draw(mask)
        for y, a, b in runs:
            draw.line((a, y, b - 1, y), fill=255)
        areas.append(
            _Area(
                count // 4, colour, mask, max(_SMOOTH, 0 if stepped else _SOFT * pixel)
            )
        )
    # Enclosing areas first
    areas.sort(key=lambda a: (-a.extent, -a.size))
    traced = [a for a in areas if not (ground and a.colour == ground[0][1])]
    coarse = [k for k, near in enumerate(_NEAR) if 2 * near >= _CLOSE * pixel]
    first = min(coarse, default=len(_NEAR) - 1)
    for start in range(max(1, first), len(_NEAR)):
        corners = sum(
            len(simplified(loop, _NEAR[start] * area.zoom**_FINER))
            for area in traced
            for loop in area.loops
        )
        if corners * _PER_CORNER <= limit:
            break
    # Too many areas for outlines everywhere: each starts as one piece
    crowded = corners * _PER_CORNER > limit and len(areas) > _MANY * limit
    if corners * _PER_CORNER > 2 * limit and not crowded:
        return None
    for area in areas:
        area.crowded = crowded
        area.coarser, area.finer, area.finest = start, start - 1, first
    if shaded:
        limit = round(limit * _TRACED)
    shapes = _all_areas(areas, state, seed, limit - len(ground), cancelled, progress)
    if shapes is None:
        return None
    if not shaded:
        entries = [(s, colours[k], 0) for s, k in (*ground, *shapes)]
        entries = _as_shares(entries)
        return entries[: len(ground)], entries[len(ground) :]
    half = (SIZE, SIZE)
    labels = large.resize(half, Image.NEAREST)
    within = labels.point(lambda v: 255 if v in shaded else 0)
    small = rgb.resize(half, Image.BOX)
    # Large shapes on top leave the fewest seams in the shading of an area
    shapes = [
        entry
        for _, group in groupby(shapes, lambda entry: entry[1])
        for entry in sorted(group, key=lambda entry: entry[0][3] * entry[0][4])
    ]
    entries = [(s, colours[k], k) for s, k in (*ground, *shapes)]
    entries = _as_shares(emblem_shade.shaded(entries, shaded, labels, small, room))
    entries = emblem_shade.glows(entries, within, full, room, seed)
    below = sum(s == entries[0][0] for s, *_ in entries) if ground else 0
    return entries[:below], entries[below:]


def _as_shares(entries):
    """entries with lengths as shares of the picture."""
    return [((s[0], *(v / SIZE for v in s[1:5]), s[5]), *rest) for s, *rest in entries]


class _Area:
    """A connected area of one colour. box is the square part of the picture,
    at twice the working size, that fills the working canvas when it is
    fitted, zoom how much larger that makes it."""

    def __init__(self, size: int, colour: int, mask, blur: float) -> None:
        self.size, self.colour, self.mask = size, colour, mask
        self.blur = ImageFilter.GaussianBlur(blur)
        x0, y0, x1, y1 = mask.getbbox()
        self.extent = (x1 - x0) * (y1 - y0)
        full = mask.width
        side = max(x1 - x0, y1 - y0) + 2 * _MARGIN
        side = min(full, max(side, math.ceil(full / _ZOOM)))
        left = max(0, min(full - side, (x0 + x1 - side) // 2))
        top = max(0, min(full - side, (y0 + y1 - side) // 2))
        self.box = (left, top, left + side, top + side)
        self.zoom = full / side
        soft = self.soft(mask)
        self.loops = contours(soft.resize((SIZE, SIZE), Image.BOX))
        # Flaws that do not show
        self.clean = 0.0
        # (flaws, shapes) found so far, the next steps of _NEAR to
        # try and the most exact one allowed
        self.options: list[tuple[float, list]] = []
        self.coarser = self.finer = self.finest = 0
        self.crowded = False
        self._under = b""

    @property
    def under(self):
        """Masks of what has the colour already when this area is painted, and
        of that together with what is painted later."""
        data = zlib.decompress(self._under)
        half = len(data) // 2
        return [
            Image.frombytes("L", self.mask.size, d) for d in (data[:half], data[half:])
        ]

    @under.setter
    def under(self, masks) -> None:
        self._under = zlib.compress(b"".join(m.tobytes() for m in masks), 1)

    def soft(self, mask: Image.Image) -> Image.Image:
        """The part of a mask in box, blurred."""
        if self.zoom == 1:
            return mask.filter(self.blur)
        x0, y0, x1, y1 = self.box
        left, top = max(0, x0 - _MARGIN), max(0, y0 - _MARGIN)
        right, bottom = min(mask.width, x1 + _MARGIN), min(mask.width, y1 + _MARGIN)
        near = mask.crop((left, top, right, bottom)).filter(self.blur)
        box = (x0 - left, y0 - top, x1 - left, y1 - top)
        return near.resize(mask.size, Image.BICUBIC, box)

    def part(self, picture: Image.Image) -> Image.Image:
        """The part of a picture in box, at its full size."""
        if self.zoom == 1:
            return picture
        return picture.resize(picture.size, Image.BICUBIC, self.box)

    def placed(self, shape):
        """A shape on the canvas of this area on that of the picture."""
        share = 1 / self.zoom
        return [
            shape[0],
            self.box[0] / 2 + shape[1] * share,
            self.box[1] / 2 + shape[2] * share,
            shape[3] * share,
            shape[4] * share,
            shape[5],
        ]


def _all_areas(areas, state, seed, limit, cancelled, progress):
    """(shape, colour) for all areas, None when cancelled."""
    state = state.copy()
    done = 0
    total = sum(a.size for a in areas)
    used = []
    # Areas that are not painted yet, and the colours of all
    later = Image.new("L", state.size)
    wanted = Image.new("L", state.size, 255)
    for area in areas:
        later = ImageChops.lighter(later, area.mask)
        wanted.paste(area.colour, (0, 0), area.mask)
    for index, area in enumerate(areas):
        done += area.size
        later = ImageChops.subtract(later, area.mask)
        same = state.point(lambda v, c=area.colour: 255 if v == c else 0)
        todo = ImageChops.subtract(area.mask, same)
        if todo.histogram()[255] < 4 * _AREA:
            continue
        rest = later
        if area.crowded:
            # No shapes to spare for what has its colour already
            wrong = ImageChops.difference(state, wanted).point(_ANY)
            rest = ImageChops.multiply(rest, wrong)
        area.under = same, ImageChops.lighter(same, rest)
        _fitted(area, 1, seed + index, total, cancelled)
        if cancelled():
            return None
        used.append(area)
        _, shapes = min(area.options, key=lambda o: o[0] + _PRICE * len(o[1]))
        for shape in shapes:
            _stamp(state, shape, area.colour)
        progress(0.7 * done / total)
    most = _CROWDED if any(area.crowded for area in areas) else _REFITS
    for refits in range(most + 1):
        chosen, count = _chosen(used, limit)
        if refits == most:
            break
        pairs = list(enumerate(zip(used, chosen, strict=True)))
        # A less exact outline may do better than one with shapes left out
        gains = [
            (flaws - min(option[0] for option in area.options), k, 1)
            for k, (area, (flaws, _)) in pairs
            if area.coarser < len(_NEAR)
        ]
        if count < _SPARE * limit:
            # And a more exact one where the outline is still rough
            gains += [
                (flaws - area.clean, k, -1)
                for k, (area, (flaws, _)) in pairs
                if area.finer >= area.finest
            ]
        gain, k, way = max(gains, default=(0, 0, 0))
        if gain <= _PRICE:
            break
        _fitted(used[k], way, seed, total, cancelled)
        if cancelled():
            return None
        progress(0.7 + 0.3 * refits / most)
    found = [
        (shape, area.colour)
        for area, (_, shapes) in zip(used, chosen, strict=True)
        for shape in shapes
    ]
    while len(found) > limit:
        # Those that cover next to nothing go
        found = found[:255]
        alone = _alone(found)
        spare = len(found) - limit
        drop = set(sorted(range(len(found)), key=alone.__getitem__)[:spare])
        found = [f for k, f in enumerate(found) if k not in drop]
    return found


def _chosen(areas, limit: int):
    """The (flaws, shapes) to use for each area and the count of all shapes:
    the most exact ones, then the cheapest savings down to limit."""
    chosen = [
        min(area.options, key=lambda o: o[0] + _SEAM * len(o[1])) for area in areas
    ]
    while (count := sum(len(shapes) for _, shapes in chosen)) > limit:
        savings = []
        for k, area in enumerate(areas):
            flaws, shapes = chosen[k]
            for n, option in enumerate(area.options):
                saved = len(shapes) - len(option[1])
                if saved > 0:
                    savings.append(((option[0] - flaws) / saved, k, n))
        if not savings:
            break
        _, k, n = min(savings)
        chosen[k] = areas[k].options[n]
    return chosen, count


def _stamp(state, shape, value: int) -> None:
    box, mask = drawn([shape[0], *(2 * v for v in shape[1:5]), shape[5]], state.width)
    state.paste(value, box[:2], mask)


def _alone(entries) -> list[int]:
    """Pixels each of up to 255 shapes shows in the picture."""
    top = Image.new("L", (2 * SIZE, 2 * SIZE), 255)
    for k, (shape, _) in enumerate(entries):
        _stamp(top, shape, k)
    return top.histogram()[: len(entries)]


def _fitted(area, way: int, seed, total, cancelled) -> None:
    """Add the shapes found for an area to its options, with the next less (way
    1) or more exact (way -1) outline. The first time, also the one piece that
    looks most like it."""
    from .emblem_fit import CIRCLE, SQUARE

    alone = area.crowded and not area.options
    if alone:
        step = area.coarser
    elif way > 0:
        step = area.coarser
        area.coarser += 1
    else:
        step = area.finer
        area.finer -= 1
    near = _NEAR[step] * area.zoom**_FINER
    same, rest = area.under
    own = area.soft(area.mask)
    wide = area.soft(ImageChops.lighter(area.mask, rest))
    if area.zoom > 1:
        # Nothing may run on past the part of the picture on the canvas
        frame = Image.new("L", wide.size)
        full = area.mask.width
        edges = [0 if v in (0, full) else 8 for v in area.box]
        frame.paste(255, (edges[0], edges[1], full - edges[2], full - edges[3]))
        wide = ImageChops.multiply(wide, frame)
    size = (SIZE, SIZE)
    loops = contours(wide.resize(size, Image.BOX))
    wide = wide.point(_HALF)
    need = own.point(_HALF)
    if same.getbbox():
        need = ImageChops.subtract(need, area.part(same).point(_HALF))
    need = ImageChops.multiply(need, wide)
    if need.histogram()[255] < 4 * _AREA:
        area.options.append((0, []))
        return
    fine = Image.new("L", wide.size, _ZERO - 20)
    fine.paste(_ZERO - 2, (0, 0), _grown(wide))
    fine.paste(_ZERO, (0, 0), wide)
    fine.paste(_ZERO + 2, (0, 0), need)
    inner = ImageChops.multiply(need, _shrunk(wide))
    fine.paste(_ZERO + 3, (0, 0), inner)

    own, free, todo = (m.resize(size, Image.NEAREST) for m in (own, wide, need))
    own = own.point(_HALF)
    field = Image.new("L", size, _OUTSIDE)
    field.paste(_BESIDE, (0, 0), _grown(free))
    field.paste(_ZERO, (0, 0), free)
    field.paste(_RIM, (0, 0), todo)
    inner = _shrunk(free, 2)
    field.paste(_OPEN, (0, 0), ImageChops.multiply(todo, inner))
    loose = Image.new("L", size, _LOOSE)
    loose.paste(field, (0, 0), free)
    # Half the size is enough for the first moves
    loose = loose.resize((SIZE // 2, SIZE // 2), Image.NEAREST)
    grid = (_GRID, _GRID)
    inside = free.resize(grid, Image.BOX).point(_HALF).tobytes()
    cells = todo.resize(grid, Image.BOX).tobytes()
    # Outlines along which nothing is open are of no use
    at = _grown(todo, 2).tobytes()
    loops = [
        loop
        for loop in loops
        if any(
            at[min(SIZE - 1, int(y)) * SIZE + min(SIZE - 1, int(x))]
            for x, y in loop[::3]
        )
    ]
    edge = sum(map(len, loops))
    area.clean = _CLEAN * edge / area.zoom**2
    least = _LEAST * area.zoom * (_NEAR[step] / _NEAR[1]) ** 1.5
    first = not area.options
    if first:
        # One piece may be all of it, a plain one before a symbol like it
        x0, y0, x1, y1 = own.getbbox()
        box = (x0 + x1) / 2, (y0 + y1) / 2, x1 - x0, y1 - y0, 0
        for kind in (SQUARE, CIRCLE, None):
            shape = [kind, *box] if kind else _letter(own)
            if shape is None:
                break
            flaws = _flaws([shape], need, wide)
            area.options.append((flaws / area.zoom**2, [area.placed(shape)]))
            if flaws < 2 * _CLEAN * edge:
                return
    if first:
        work = _Cover(field.copy(), loose, seed)
        found = []
        for shape in poses(own, 8, True):
            _, shape = work.climb(field, shape, 80, 0.05)
            flaws = _flaws([shape], need, wide) / area.zoom**2
            found.append((flaws, [area.placed(shape)]))
        area.options += sorted(found, key=lambda f: f[0])[:1]
        if alone and found:
            return
    corners = (
        simplified(loop, max(1, min(near, len(loop) / 40)), True) for loop in loops
    )
    corners = [c for c in corners if len(c) > 2]
    round_: list = []
    plain: list = []
    for library in (False, True):
        work = _Cover(field.copy(), loose, seed)
        if not round_:
            round_ = work.rounded(loops)
            round_ += work.bows(loops, own)
        pool = round_[:]
        if library:
            tries = 4 + _TRIES * area.size // total
            pool += work.strokes(own, inside, cells, tries, cancelled)
        for turn in range(3):
            if turn or not plain:
                found = [edge for c in corners for edge in work.edges(c)]
                if not turn:
                    # The same for both ways, as nothing is covered yet
                    plain, fees = found, work.fees
            else:
                found, work.fees = plain, fees
            pool += found
            work.take(pool, least)
            pool = []
        work.take(work.spots(), least)
        if cancelled():
            return
        work.shapes = [shape for _, shape in _needed(work.shapes, todo)]
        before = _flaws(work.shapes, need, wide), work.shapes[:]
        work.settle(fine, _SETTLED)
        shapes = [shape for _, shape in _needed(work.shapes, todo)]
        flaws, shapes = min(before, (_flaws(shapes, need, wide), shapes))
        area.options.append(
            (flaws / area.zoom**2, [area.placed(shape) for shape in shapes])
        )
        for least_ in _FEWER:
            fewer = [s for _, s in _needed(shapes, todo, int(least_ * area.zoom))]
            if len(fewer) < len(shapes):
                shapes = fewer
                worse = _flaws(shapes, need, wide) / area.zoom**2
                area.options.append((worse, [area.placed(s) for s in shapes]))
        if flaws < _CLEAN * edge or area.size < _LIBRARY * total:
            # Close enough, so the long search is not worth it
            return


def _background(picture):
    """Gradient squares for the smooth background of a picture or of the part
    on one side of a straight line, as (entries, RGBA picture of them)."""
    from .emblem_fit import SQUARE, gradient_base

    size = picture.width
    if picture.getchannel("A").getextrema()[0] < 255:
        return None
    boxes = [(0, 0, size, size)]
    rgb = picture.convert("RGB")
    for strip in (rgb.resize((1, size), Image.BOX), rgb.resize((size, 1), Image.BOX)):
        tall = strip.height > 1
        turned = strip if tall else strip.transpose(Image.Transpose.ROTATE_270)
        below = turned.copy()
        below.paste(turned, (0, -1))
        step = ImageChops.difference(turned, below).convert("L").tobytes()
        at = max(range(size // 8, size - size // 8), key=step.__getitem__) + 1
        if step[at - 1] >= _STEP_UP:
            first = at > size / 2
            span = (0, at) if first else (at, size)
            boxes.append(
                (0, span[0], size, span[1]) if tall else (span[0], 0, span[1], size)
            )
    even = [c for n, c in rgb.getcolors(size * size) if n > _EVEN * size * size]
    best = None
    for box in boxes:
        part = picture.crop(box)
        found = gradient_base(part.resize((size, size), Image.LANCZOS))
        if found is None:
            continue
        layers, image = found
        base = Image.new("RGBA", picture.size)
        part = image.convert("RGBA").resize(
            (box[2] - box[0], box[3] - box[1]), Image.BICUBIC
        )
        base.paste(part, box[:2])
        base.info["even"] = even
        same = ImageChops.invert(_apart_from(picture, base))
        alike = same.histogram()[255]
        off = _distance(picture, base.convert("RGB")).histogram(same)
        if sum(off[_SHADE:]) > _SCENE * alike:
            continue
        if best is None or alike > 1.01 * best[0]:
            x0, y0, x1, y1 = (v / size for v in box)
            shape = (SQUARE, (x0 + x1) / 2, (y0 + y1) / 2, x1 - x0, y1 - y0, 0)
            entries = [(shape, colour, gradient) for gradient, colour in layers]
            best = alike, entries, base
    return best and best[1:]


def _merged(colours, picture, alpha):
    """At most _COLOURS of colours, near shades mixed. An area for each step of
    a shading would take more shapes than there are."""
    if len(colours) <= _COLOURS:
        return colours
    solid = alpha.point(_HALF)
    counts = _nearest(picture.convert("RGB"), colours).histogram(solid)
    left = [(n, c) for n, c in zip(counts, colours, strict=False) if n]
    while len(left) > _COLOURS:
        # The pair whose pixels change least
        _, one, other = min(
            (math.dist(a[1], b[1]) ** 2 * a[0] * b[0] / (a[0] + b[0]), a, b)
            for k, a in enumerate(left)
            for b in left[k + 1 :]
        )
        left.remove(one)
        left.remove(other)
        count = one[0] + other[0]
        mixed = (
            round((a * one[0] + b * other[0]) / count)
            for a, b in zip(one[1], other[1], strict=True)
        )
        left.append((count, tuple(mixed)))
    return [c for _, c in sorted(left, reverse=True)]


def fit(picture, limit: int, seed: int, cancelled, progress, shading=False):
    """(shape, colour, gradient piece) entries for a square RGBA picture as
    in emblem_fit.fit, None when it is not made of few flat areas."""
    from .emblem_fit import FINE, palette

    fine = picture.resize((FINE, FINE), Image.LANCZOS)
    alpha = fine.getchannel("A")
    layers, base = _background(fine) or ([], None)
    if base is not None:
        alpha = ImageChops.multiply(alpha, _apart_from(fine, base))
    colours = _merged(palette(fine, alpha), fine, alpha)
    if not colours:
        return layers or None
    found = cover(
        picture, colours, limit - len(layers), seed, cancelled, progress, base, shading
    )
    if found is None:
        return None
    ground, shapes = found
    return ground + layers + shapes


def _gradient(shape, piece: int, box) -> Image.Image:
    """Mask of a gradient piece on the square of a shape, the part in box."""
    _, cx, cy, w, h, angle = shape
    texture = piece_mask(piece)
    cos, sin = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    (tw, th), (x0, y0) = texture.size, box[:2]
    a, b = cos * tw / w, sin * tw / w
    d, e = -sin * th / h, cos * th / h
    matrix = (
        *(a, b, tw / 2 + a * (x0 - cx) + b * (y0 - cy)),
        *(d, e, th / 2 + d * (x0 - cx) + e * (y0 - cy)),
    )
    size = (box[2] - x0, box[3] - y0)
    return texture.transform(size, Image.AFFINE, matrix, Image.BILINEAR)


def tinted(shape, gradient: int, size: int):
    """drawn with the gradient piece, if any, on it."""
    box, mask = drawn(shape, size)
    if gradient:
        mask = ImageChops.multiply(mask, _gradient(shape, gradient, box))
    return box, mask


def rendered(entries, size: int = SIZE) -> Image.Image:
    """RGBA picture of (shape, colour, gradient piece) entries."""
    out = Image.new("RGBA", (size, size))
    for shape, colour, gradient in entries:
        shape = [shape[0], *(v * size for v in shape[1:5]), shape[5]]
        box, mask = tinted(shape, gradient, size)
        out.paste((*colour, 255), box[:2], mask)
    return out
