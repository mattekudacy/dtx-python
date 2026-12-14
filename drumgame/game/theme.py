"""The anime-arcade look: a live-concert stage behind brushed-steel panels and
glossy buttons (the pieces are in art.py; this is the palette, the stage and
the motion helpers).

The stage is built from SVG layers, rasterised once per window size: a deep
blue and purple sky with haze and bokeh, the lighting truss, coloured
spotlight beams and the crowd. Only the beams move: each is pre-rendered
pointing straight down and swept by drawing it as a stack of horizontal
strips, each shifted sideways, which is a shear and costs a few blits.
`draw(screen, 0.0)` is always the same still frame, which is how reduced
motion and the play screen get a stage that does not move.

Lane colours stay as they are: they carry meaning.
"""

from __future__ import annotations

import math
import random
from itertools import pairwise

import pygame

from drumgame.game import art, svg
from drumgame.game.ui import Color, mix

# The stage's own colours.
NIGHT: Color = (5, 6, 22)
STAGE_BLUE: Color = (22, 30, 92)
STAGE_PURPLE: Color = (62, 22, 110)
HAZE: Color = (120, 70, 230)
CYAN: Color = (70, 220, 255)
PINK: Color = (255, 70, 190)
YELLOW: Color = (255, 214, 70)
VIOLET: Color = (150, 90, 255)
GOLD: Color = (255, 196, 60)
TEXT_GLOW: Color = (255, 248, 236)  # warm white for titles

# Where the truss's lamps are, as a share of the width (see truss.svg).
LAMPS = (0.07, 0.2, 0.33, 0.5, 0.67, 0.8, 0.93)
TRUSS_ASPECT = 120 / 1600
LAMP_Y = 93 / 120  # lamp lens, as a share of the truss's height
CROWD_ASPECT = 320 / 1600
STRIP_SHIFT = 2.0  # most pixels one slice of a swept beam is shifted from the next

# (lamp, colour, resting angle in degrees (+ leans right going down), sweep
# amplitude, sweep period in seconds, phase)
BEAMS: tuple[tuple[int, Color, float, float, float, float], ...] = (
    (0, (70, 130, 255), 26.0, 7.0, 9.0, 0.0),
    (1, (255, 80, 200), 12.0, 8.0, 11.0, 1.3),
    (2, (255, 200, 90), -10.0, 7.0, 8.0, 2.1),
    (3, (150, 100, 255), 4.0, 9.0, 12.0, 0.6),
    (4, (90, 220, 255), 10.0, 7.0, 10.0, 3.0),
    (5, (255, 90, 170), -13.0, 8.0, 9.5, 4.2),
    (6, (90, 140, 255), -26.0, 7.0, 11.5, 5.0),
)


def gradient(size: tuple[int, int], stops: list[tuple[float, Color]]) -> pygame.Surface:
    """A vertical gradient through `stops` (position 0..1, colour), in order."""
    w, h = size
    surf = pygame.Surface(size)
    for y in range(h):
        k = y / max(1, h - 1)
        for (p0, c0), (p1, c1) in pairwise(stops):
            if k <= p1:
                span = max(1e-9, p1 - p0)
                surf.fill(mix(c0, c1, max(0.0, (k - p0) / span)), (0, y, w, 1))
                break
        else:
            surf.fill(stops[-1][1], (0, y, w, 1))
    return surf


def sky_svg(w: int, h: int, seed: int = 3) -> str:
    """The back of the stage: night sky, coloured haze and out-of-focus lights."""
    defs = art.linear("sky", 0, 0, 0, h, [
        (0.0, NIGHT, 1), (0.3, STAGE_BLUE, 1), (0.58, STAGE_PURPLE, 1),
        (0.8, (30, 12, 62), 1), (1.0, NIGHT, 1),
    ])  # fmt: skip
    body = f'<rect x="0" y="0" width="{w}" height="{h}" fill="url(#sky)"/>'
    hazes = [
        (0.5, 0.58, 0.62, HAZE, 0.42), (0.12, 0.42, 0.42, (40, 110, 255), 0.32),
        (0.88, 0.45, 0.42, (255, 60, 170), 0.26), (0.5, 0.95, 0.55, (110, 60, 220), 0.3),
    ]  # fmt: skip
    for i, (fx, fy, fr, color, a) in enumerate(hazes):
        defs += art.radial(f"h{i}", fx * w, fy * h, fr * w, [(0, color, a), (1, color, 0)])
        body += f'<rect x="0" y="0" width="{w}" height="{h}" fill="url(#h{i})"/>'
    rng = random.Random(seed)
    colors = [(90, 160, 255), (255, 110, 210), (255, 210, 120), (170, 120, 255), (110, 230, 255)]
    for i in range(46):
        x, y = rng.uniform(0, w), rng.uniform(0.12, 0.72) * h
        r = rng.uniform(0.004, 0.022) * w
        c = rng.choice(colors)
        a = rng.uniform(0.18, 0.5)
        defs += art.radial(f"b{i}", x, y, r, [(0, c, a), (0.6, c, a * 0.55), (1, c, 0)])
        body += f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r:.1f}" fill="url(#b{i})"/>'
    return art.doc(w, h, body, defs)


def beam_svg(width: int, length: int, color: Color, strength: float = 1.0) -> str:
    """A spotlight beam pointing straight down from the top centre: soft-edged
    (nested translucent cones, widest faintest), fading with distance, with a
    brighter core."""
    cx = width / 2
    a = strength
    defs = art.linear("b", 0, 0, 0, length, [(0, art.shade(color, 0.45), 0.34 * a),
                                            (0.4, color, 0.13 * a), (1, color, 0)])  # fmt: skip
    defs += art.linear(
        "c",
        0,
        0,
        0,
        length * 0.75,
        [(0, art.WHITE, 0.4 * a), (0.45, color, 0.1 * a), (1, color, 0)],
    )
    body = ""
    for k in (1.0, 0.82, 0.64, 0.46, 0.3):
        half = width / 2 * k
        body += art.poly([(cx - width * 0.025 * k, 0), (cx + width * 0.025 * k, 0),
                          (cx + half, length), (cx - half, length)], "url(#b)")  # fmt: skip
    body += art.poly([(cx - width * 0.012, 0), (cx + width * 0.012, 0),
                      (cx + width * 0.12, length * 0.75), (cx - width * 0.12, length * 0.75)],
                     "url(#c)")  # fmt: skip
    return art.doc(width, length, body, defs)


def premultiplied(src: pygame.Surface) -> pygame.Surface:
    """`src` laid over black, for additive blits (BLEND_RGB_ADD ignores alpha)."""
    out = pygame.Surface(src.get_size())
    out.blit(src, (0, 0))
    return out


def strip_height(lean: float) -> int:
    """How tall the slices of a beam leaning `lean` (tan of its angle) can be
    while each is shifted at most STRIP_SHIFT pixels from the next."""
    return max(2, min(48, int(STRIP_SHIFT / max(abs(lean), 1e-6))))


class Backdrop:
    """The concert stage, built once per size; `draw` is a few blits.

    `dim` (0 to 1) darkens the whole stage, for screens where what sits on it
    has to stay readable (the play screen)."""

    def __init__(self, size: tuple[int, int], dim: float = 0.0) -> None:
        self.size = size
        self.dim = dim
        w, h = size
        base = svg.render(sky_svg(w, h), size).copy()
        th = max(8, round(w * TRUSS_ASPECT))
        self.truss_y = round(h * 0.015)
        base.blit(svg.load("truss", (w, th)), (0, self.truss_y))
        self.lamp_y = self.truss_y + round(th * LAMP_Y)
        self._base = base.convert() if pygame.display.get_surface() else base
        # Beams: one pre-rendered, premultiplied (on black) surface per beam,
        # added onto the stage so they read as light.
        length = round(h * 0.82)
        width = round(length * 0.36)
        self._beams: list[tuple[pygame.Surface, int, Color, float, float, float, float]] = []
        for lamp, color, rest, sweep, period, phase in BEAMS:
            light = pygame.Surface((width, length))
            light.blit(svg.render(beam_svg(width, length, color), (width, length)), (0, 0))
            self._beams.append((light, round(LAMPS[lamp] * w), color, rest, sweep, period, phase))
        flare = max(6, round(h * 0.06))
        self._flare = premultiplied(art.glow_surface(flare, (255, 210, 170), 0.6))
        ch = max(8, round(w * CROWD_ASPECT))
        self._crowd = svg.load("crowd", (w, ch))
        self.crowd_y = h - ch
        self._shade: pygame.Surface | None = None
        if dim > 0:
            self._shade = pygame.Surface(size, pygame.SRCALPHA)
            self._shade.fill((*NIGHT, round(255 * min(1.0, dim))))
        self._still: pygame.Surface | None = None
        self._strip_cache: dict[tuple[int, int], list] = {}

    def _strips(self, index: int, sh: int) -> list[tuple[int, float, int, pygame.Rect]]:
        """Beam `index` cut into slices `sh` tall: (top, middle, half width
        covered, source rect) each. Only the part of a slice the cone covers
        is kept (it widens downward)."""
        key = (index, sh)
        strips = self._strip_cache.get(key)
        if strips is None:
            light = self._beams[index][0]
            bw, bh = light.get_size()
            strips = []
            for y in range(0, bh, sh):
                half = min(bw // 2, round(bw * (0.03 + 0.5 * (y + sh) / bh)) + 2)
                strips.append((y, y + sh / 2, half, pygame.Rect(bw // 2 - half, y, 2 * half, sh)))
            self._strip_cache[key] = strips
        return strips

    def beam_angle(self, index: int, t: float) -> float:
        """Where beam `index` points at time `t`, in degrees from straight down."""
        _light, _x, _c, rest, sweep, period, phase = self._beams[index]
        if t == 0.0:
            return rest
        return rest + sweep * math.sin(2 * math.pi * t / period + phase)

    def _compose(self, screen: pygame.Surface, t: float) -> None:
        screen.blit(self._base, (0, 0))
        blits: list = []
        add = pygame.BLEND_RGB_ADD
        top = self.lamp_y
        for i, (light, x, *_rest) in enumerate(self._beams):
            lean = math.tan(math.radians(self.beam_angle(i, t)))
            blits.extend(
                (light, (x - half + round(mid * lean), top + y), area, add)
                for y, mid, half, area in self._strips(i, strip_height(lean))
            )
        screen.blits(blits, doreturn=False)
        fh = self._flare.get_width() // 2
        for f in LAMPS:
            screen.blit(
                self._flare, (round(f * self.size[0]) - fh, self.lamp_y - fh), special_flags=add
            )
        screen.blit(self._crowd, (0, self.crowd_y))
        if self._shade is not None:
            screen.blit(self._shade, (0, 0))

    def draw(self, screen: pygame.Surface, t: float = 0.0) -> None:
        if t == 0.0:  # the still frame: composed once, then one blit
            if self._still is None:
                still = pygame.Surface(self.size)
                self._compose(still, 0.0)
                self._still = still.convert() if pygame.display.get_surface() else still
            screen.blit(self._still, (0, 0))
        else:
            self._compose(screen, t)


# -- motion ---------------------------------------------------------------------


def approach(current: float, target: float, dt: float, rate: float = 14.0) -> float:
    """`current` moved toward `target` by smoothing: the same at any frame rate.
    A rate of 14 closes about 90% of the gap in a sixth of a second."""
    k = 1 - math.exp(-rate * max(0.0, min(dt, 0.25)))
    return current + (target - current) * k


def entrance(
    now: float, born: float, index: int, stagger: float = 0.05, length: float = 0.32
) -> float:
    """How far in (0 to 1, eased) the `index`-th item of a screen opened at `born` is."""
    k = (now - born - index * stagger) / length
    return 1 - (1 - max(0.0, min(1.0, k))) ** 3


def pulse(t: float, period: float = 1.6) -> float:
    """0..1 breathing, for lit edges that should not sit perfectly still."""
    return 0.5 + 0.5 * math.sin(t * 2 * math.pi / period)


# -- the old neon pieces ----------------------------------------------------------
# Still used by screens not yet moved to the steel-and-glass kit.

CARD: Color = (14, 8, 34)
CARD_EDGE: Color = (96, 70, 170)


def skew_points(rect: pygame.Rect, skew: int) -> list[tuple[int, int]]:
    return [
        (rect.left + skew, rect.top), (rect.right, rect.top),
        (rect.right - skew, rect.bottom), (rect.left, rect.bottom),
    ]  # fmt: skip


def glow(target, rect, color, spread, strength=1.0, skew=0) -> None:
    pass


def skewed(target, rect, skew, fill=CARD, edge=CARD_EDGE, alpha=215, edge_width=2) -> None:
    pts = skew_points(rect, skew)
    if fill is not None:
        layer = pygame.Surface(rect.size, pygame.SRCALPHA)
        pygame.draw.polygon(layer, (*fill, alpha), [(x - rect.x, y - rect.y) for x, y in pts])
        target.blit(layer, rect.topleft)
    if edge is not None:
        pygame.draw.polygon(target, edge, pts, edge_width)


def neon_card(target, rect, color, skew, lit=1.0, edge_width=2) -> None:
    skewed(target, rect, skew, CARD, mix(CARD_EDGE, color, lit), 225, edge_width)
