"""
Finishing touches on an emblem made from a picture.

Shapes are moved, added and replaced by what that does to the whole emblem, all
shapes on top of each other, compared with the picture.
"""

from __future__ import annotations

import math
import random
from operator import mul

from PIL import Image, ImageChops, ImageStat

from .emblem_outline import SIZE, _gradient, _split, drawn

# Colour difference from which a pixel is clearly off, and what it costs on top.
# Shading is missed less
_OFF = 60
_WRONG = 1000
_COST = [v + (_WRONG if v >= _OFF else 0) for v in range(256)]
_BAD = [255 if v >= _OFF else 0 for v in range(256)]
# Times the size masks are drawn at for smooth edges, up to this many pixels wide
_FINE = ((4, 128), (2, 1024))
# Room in pixels around a shape it may move into
_ROOM = 10
# Moves tried for each shape, and for each start of a new one
_MOVES = 40
_STARTS = 70
# Least wrong pixels in one place that are worth a shape, the cost it has to
# remove, and the places tried without success before the rest is left
_SPOT = 10
_GAIN = 3000
_MISSES = 30
# Times shapes are moved and then replaced
_ROUNDS = 2


class _Emblem:
    """Shapes as [shape in pixels, [(colour, gradient)], box, masks]."""

    def __init__(self, entries, picture: Image.Image, seed: int) -> None:
        size = (SIZE, SIZE)
        self.rnd = random.Random(seed)
        target = picture.resize(size, Image.LANCZOS)
        # Edges as sharp as those of shapes, also in an enlarged picture
        sharp = max(1, 2 * SIZE / picture.width)
        solid = target.getchannel("A").point(
            [max(0, min(255, round(128 + sharp * (v - 128)))) for v in range(256)]
        )
        # As painted on nothing
        self.target = Image.composite(target, Image.new("RGBA", size), solid)
        self.target.putalpha(solid)
        self.shapes: list[list] = []
        for shape, colour, gradient in entries:
            if self.shapes and self.shapes[-1][0] == shape:
                self.shapes[-1][1].append((colour, gradient))
            else:
                self.shapes.append([shape, [(colour, gradient)]])
        for k, (shape, tints) in enumerate(self.shapes):
            shape = [shape[0], *(v * SIZE for v in shape[1:5]), shape[5]]
            self.shapes[k] = self.made(shape, tints)

    def entries(self) -> list[tuple]:
        return [
            ((s[0], *(v / SIZE for v in s[1:5]), s[5]), colour, gradient)
            for s, tints, *_ in self.shapes
            for colour, gradient in tints
        ]

    def count(self) -> int:
        return sum(len(tints) for _, tints, *_ in self.shapes)

    @staticmethod
    def made(shape, tints):
        box, mask = smooth(shape)
        masks = [
            ImageChops.multiply(mask, _gradient(shape, gradient, box))
            if gradient
            else mask
            for _, gradient in tints
        ]
        return [shape, tints, box, masks]

    @staticmethod
    def paint(out, made, window) -> None:
        at = (made[2][0] - window[0], made[2][1] - window[1])
        for (colour, _), mask in zip(made[1], made[3], strict=True):
            out.paste((*colour, 255), at, mask)

    def around(self, box):
        return (
            max(0, box[0] - _ROOM),
            max(0, box[1] - _ROOM),
            min(SIZE, box[2] + _ROOM),
            min(SIZE, box[3] + _ROOM),
        )

    def view(self, window, skip=None):
        """A function for the cost of window with a shape, or none, in place of
        shape skip, or on top."""
        size = (window[2] - window[0], window[3] - window[1])
        below = Image.new("RGBA", size)
        above = through = None
        for k, made in enumerate(self.shapes):
            box = made[2]
            if k == skip:
                above, through = Image.new("RGBA", size), Image.new("L", size, 255)
            elif (
                box[0] < window[2]
                and box[2] > window[0]
                and box[1] < window[3]
                and box[3] > window[1]
            ):
                self.paint(below if above is None else above, made, window)
                if above is not None:
                    at = (box[0] - window[0], box[1] - window[1])
                    for mask in made[3]:
                        through.paste(0, at, mask)
        if through is not None:
            if through.getextrema()[0] == 255:
                through = None
            else:
                through = Image.merge("RGBA", (through,) * 4)
        target = self.target.crop(window)

        def cost(made=None) -> float:
            out = below
            if made is not None:
                box = made[2]
                if (
                    box[0] < window[0]
                    or box[1] < window[1]
                    or box[2] > window[2]
                    or box[3] > window[3]
                ):
                    return math.inf
                out = below.copy()
                self.paint(out, made, window)
            if through is not None:
                out = ImageChops.add(ImageChops.multiply(out, through), above)
            return sum(map(mul, _off(out, target).histogram(), _COST))

        return cost

    def moved(self, shape, heat: float):
        """shape with a random change, in pixels about heat."""
        kind, cx, cy, w, h, angle = shape
        rnd = self.rnd
        move = rnd.randrange(8)
        by = rnd.gauss(0, heat)
        if move < 2:
            cx, cy = cx + by, cy + rnd.gauss(0, heat)
        elif move < 6:
            # One side
            rad, side = math.radians(angle), rnd.choice((-0.5, 0.5))
            if move < 4:
                by = max(by, 1.5 - w)
                cx, cy = cx + side * by * math.cos(rad), cy + side * by * math.sin(rad)
                w += by
            else:
                by = max(by, 1.5 - h)
                cx, cy = cx - side * by * math.sin(rad), cy + side * by * math.cos(rad)
                h += by
        elif move == 6:
            turn = max(1, round(abs(math.degrees(2 * by / max(w, h)))))
            angle = (angle + rnd.choice((-turn, turn))) % 360
        else:
            share = math.exp(by / max(8, w, h))
            w, h = max(1.5, w * share), max(1.5, h * share)
        return [kind, cx, cy, w, h, angle]

    def climb(self, made, cost, value, steps: int, heat: float):
        for k in range(steps):
            shape = self.moved(made[0], 0.3 + heat * (1 - k / steps))
            other = self.made(shape, made[1])
            found = cost(other)
            if found < value:
                value, made = found, other
        return value, made

    def settle(self, cancelled) -> None:
        """Move each shape to where it does best."""
        for k, made in enumerate(self.shapes):
            if cancelled():
                return
            window = self.around(made[2])
            cost = self.view(window, k)
            _, other = self.climb(made, cost, cost(made), _MOVES, 1.5)
            if other is made:
                continue
            # Soft layers on top of each other round off in view
            before = self.view(window)()
            self.shapes[k] = other
            if self.view(window)() >= before:
                self.shapes[k] = made

    def spare(self, k: int) -> float:
        """Cost of leaving out shape k."""
        made = self.shapes[k]
        cost = self.view(made[2], k)
        return cost() - cost(made)

    def spots(self):
        """(pixels, runs) of the places where the emblem is clearly off, runs
        as from emblem_outline._split, largest first."""
        out = Image.new("RGBA", self.target.size)
        for made in self.shapes:
            self.paint(out, made, (0, 0))
        off = _off(out, self.target)
        # A new shape cannot make anything transparent
        bad = ImageChops.multiply(off.point(_BAD), self.target.getchannel("A"))
        data = bad.tobytes()
        rows = [bytearray(data[y * SIZE : (y + 1) * SIZE]) for y in range(SIZE)]
        found = []
        for count, value, runs in _split(rows, 2):
            if value and count >= _SPOT:
                found.append((count, runs))
        found.sort(key=lambda f: -f[0])
        return found

    def starts(self, runs):
        """Shapes about as large as the spot that runs cover."""
        from .emblem_fit import CIRCLE, ISOSCELES, SQUARE

        count = sum(b - a for _, a, b in runs)
        cx = sum((a + b) * (b - a) for _, a, b in runs) / 2 / count
        cy = sum((y + 0.5) * (b - a) for y, a, b in runs) / count
        xx = sum(
            (b - a) * (((a + b) / 2 - cx) ** 2 + (b - a) ** 2 / 12) for _, a, b in runs
        )
        yy = sum((b - a) * (y + 0.5 - cy) ** 2 for y, a, b in runs)
        xy = sum((b - a) * ((a + b) / 2 - cx) * (y + 0.5 - cy) for y, a, b in runs)
        turn = math.atan2(2 * xy, xx - yy) / 2
        mean, apart = (xx + yy) / 2, math.hypot((xx - yy) / 2, xy)
        long = math.sqrt(12 * (mean + apart) / count)
        short = math.sqrt(12 * max(0.1, mean - apart) / count)
        angle = round(math.degrees(turn)) % 360
        long, short = max(2, long), max(2, short)
        yield [SQUARE, cx, cy, long, short, angle]
        yield [CIRCLE, cx, cy, 1.15 * long, 1.15 * short, angle]
        for quarter in (90, 270):
            side = (angle + quarter) % 360
            yield [ISOSCELES, cx, cy, 1.4 * short, 1.3 * long, side]

    def patched(self, runs):
        """(gain, shape) of the best new shape for a spot."""
        box = (
            min(a for _, a, _ in runs),
            runs[0][0],
            max(b for _, _, b in runs),
            max(y for y, _, _ in runs) + 1,
        )
        window = self.around(self.around(box))
        # The colour most of it has
        part = self.target.convert("RGB")
        line = b"".join(part.crop((a, y, b, y + 1)).tobytes() for y, a, b in runs)
        strip = Image.frombytes("RGB", (len(line) // 3, 1), line)
        few = strip.quantize(3, dither=Image.Dither.NONE)
        top = max(few.getcolors())[1]
        mask = few.point(lambda v: 255 if v == top else 0, "L")
        colour = tuple(round(v) for v in ImageStat.Stat(strip, mask).median)
        cost = self.view(window)
        before = cost()
        found = []
        for shape in self.starts(runs):
            made = self.made(shape, [(colour, 0)])
            found.append((cost(made), made))
        found.sort(key=lambda f: f[0])
        best = math.inf, None
        for value, made in found[:2]:
            best = min(
                best, self.climb(made, cost, value, _STARTS, 3), key=lambda b: b[0]
            )
        return before - best[0], best[1]

    def patch(self, limit: int, cancelled) -> None:
        """Put shapes on the worst places, in place of the ones that do least
        when there are limit already."""
        costs = None
        misses = 0
        done = set()
        while misses < _MISSES:
            fresh = False
            for _, runs in self.spots():
                key = runs[0]
                if key in done:
                    continue
                if cancelled():
                    return
                done.add(key)
                gain, made = self.patched(runs)
                if gain < _GAIN:
                    misses += 1
                    if misses >= _MISSES:
                        break
                    continue
                if self.count() >= limit:
                    if costs is None:
                        costs = [self.spare(k) for k in range(len(self.shapes))]
                    order = sorted(
                        range(len(costs)),
                        key=lambda k: costs[k] / len(self.shapes[k][1]),
                    )
                    k = order[0]
                    # What is on top of it may have changed
                    costs[k] = self.spare(k)
                    if costs[k] + _GAIN > gain:
                        misses += 1
                        continue
                    del self.shapes[k], costs[k]
                self.shapes.append(made)
                if costs is not None:
                    costs.append(gain)
                fresh = True
                misses = 0
            if not fresh:
                return


def smooth(shape):
    """emblem_outline.drawn in pixels of SIZE, with soft edges."""
    _, cx, cy, w, h, _ = shape
    reach = math.hypot(w, h)
    times = next((t for t, most in _FINE if reach <= most), 1)
    # Around the shape, so that the mask is no larger than needed
    left, top = math.floor(cx - reach / 2) - 1, math.floor(cy - reach / 2) - 1
    size = math.ceil(reach) + 3
    moved = [
        shape[0],
        (cx - left) * times,
        (cy - top) * times,
        w * times,
        h * times,
        shape[5],
    ]
    box, mask = drawn(moved, size * times)
    x0, y0 = box[0] // times, box[1] // times
    x1, y1 = -(-box[2] // times), -(-box[3] // times)
    even = Image.new("L", ((x1 - x0) * times, (y1 - y0) * times))
    even.paste(mask, (box[0] - x0 * times, box[1] - y0 * times))
    mask = even.reduce(times)
    x0, y0, x1, y1 = x0 + left, y0 + top, x1 + left, y1 + top
    inside = (max(0, x0), max(0, y0), min(SIZE, x1), min(SIZE, y1))
    if inside[2] <= inside[0] or inside[3] <= inside[1]:
        return (0, 0, 1, 1), Image.new("L", (1, 1))
    if inside != (x0, y0, x1, y1):
        mask = mask.crop(
            (inside[0] - x0, inside[1] - y0, inside[2] - x0, inside[3] - y0)
        )
    return inside, mask


def _off(out, target) -> Image.Image:
    diff = ImageChops.difference(out, target)
    colour = diff.convert("RGB").convert("L", (0.6, 0.7, 0.5, 0))
    return ImageChops.lighter(colour, diff.getchannel("A"))


def measure(entries, picture: Image.Image) -> float:
    """Mean cost per pixel of (shape, colour, gradient piece) entries against the
    square RGBA picture."""
    emblem = _Emblem(entries, picture, 0)
    return emblem.view((0, 0, SIZE, SIZE))() / SIZE**2


def touched(entries, picture: Image.Image, limit: int, seed: int, cancelled, progress):
    """(shape, colour, gradient piece) entries, at most limit, closer to the
    square RGBA picture."""
    emblem = _Emblem(entries, picture, seed)
    for k in range(_ROUNDS):
        emblem.settle(cancelled)
        emblem.patch(limit, cancelled)
        progress((k + 1) / (_ROUNDS + 1))
    emblem.settle(cancelled)
    return emblem.entries()
