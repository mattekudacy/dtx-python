"""The pieces of the title screen, drawn once for a window size so that a frame
only blits: the dark stage and its spotlights, the drum kit, the big cymbal
behind the mascot, the drumsticks of the count-in and the confetti.

Confetti flies by formula: where a piece is depends only on how long ago it was
fired, so nothing is stepped from frame to frame and any moment can be drawn.
"""

from __future__ import annotations

import math
import random
import re
from dataclasses import dataclass

import pygame

from drumgame.game import art, svg, theme, ui
from drumgame.game.ui import LANE_COLORS, Color

STEEL_DARK: Color = (52, 56, 104)
STEEL_LIGHT: Color = (190, 200, 240)


# -- the kit ---------------------------------------------------------------------


@dataclass(frozen=True)
class Spot:
    """A piece of the kit: where it stands and what it is. Distances are design
    pixels: `x` from the middle of the window, `y` from its bottom edge."""

    lane: str
    icon: str  # an SVG asset
    x: float
    y: float
    size: float
    lit: int  # which count of the count-in turns its light on, 1 to 4


KIT: tuple[Spot, ...] = (
    Spot("crash_l", "cymbal", -488, 470, 272, 1),
    Spot("ride", "cymbal", 488, 470, 272, 2),
    Spot("hihat", "hihat", -532, 280, 210, 2),
    Spot("tom_mid", "drum", 540, 268, 200, 1),
    Spot("snare", "drum", -486, 108, 250, 3),
    Spot("tom_floor", "drum", 486, 108, 268, 3),
)
SWING = tuple(range(-14, 15, 2))  # degrees a struck cymbal is drawn at


def swing(age: float) -> float:
    """How far a cymbal struck `age` seconds ago leans, in degrees."""
    return 14 * math.exp(-3.2 * age) * math.cos(13 * age) if 0 <= age < 2 else 0.0


def dip(age: float) -> float:
    """How far down a drum struck `age` seconds ago is pushed, 0 to 1."""
    return math.exp(-13 * age) if 0 <= age < 0.6 else 0.0


def _cymbal_svg(name: str) -> str:
    """A cymbal without its stand, in the middle of its picture so it can turn."""
    text = re.sub(r'<line [^>]*y2="94"[^>]*/>|<path d="M50,94[^>]*/>', "", svg.text_of(name))
    middle = 40 if name == "cymbal" else 44
    return text.replace('viewBox="0 0 100 100"', f'viewBox="0 {middle - 50} 100 100"')


class Kit:
    """The drums at the sides of the stage."""

    def __init__(self, size: tuple[int, int], text: ui.Text) -> None:
        px = text.px
        w, h = size
        self.px = px
        self.floor = h
        self.at: dict[str, tuple[int, int]] = {}
        self._pictures: dict[str, list[pygame.Surface]] = {}
        widest = w / 2 - px(84)
        for spot in KIT:
            x = math.copysign(min(px(abs(spot.x)), widest), spot.x)
            self.at[spot.lane] = (round(w / 2 + x), h - px(spot.y))
            side = px(spot.size)
            colors = art.icon_colors(LANE_COLORS[spot.lane])
            if spot.icon == "drum":
                self._pictures[spot.lane] = [svg.load("drum", (side, side), colors)]
            else:
                flat = svg.render(svg.recolor(_cymbal_svg(spot.icon), colors), (side, side))
                lean = -7 if spot.x < 0 else 7  # set up facing the player
                self._pictures[spot.lane] = [
                    pygame.transform.rotozoom(flat, a - lean, 1.0) for a in SWING
                ]

    def draw(self, screen: pygame.Surface, spot: Spot, age: float, drop: int, dx: int) -> None:
        """One piece, struck `age` seconds ago, `drop` pixels below its place."""
        px = self.px
        x, y = self.at[spot.lane]
        x, y = x + dx, y + drop
        pictures = self._pictures[spot.lane]
        if spot.icon == "drum":
            y += round(px(12) * dip(age))
            for side in (-1, 1):  # its legs
                leg = x + side * px(spot.size * 0.33)
                self._rod(screen, (leg, y), (leg + side * px(8), self.floor + drop), 9)
            picture = pictures[0]
        else:
            self._rod(screen, (x, y), (x, self.floor + drop), 11)
            turn = swing(age) * (1 if spot.x < 0 else -1)
            step = min(range(len(SWING)), key=lambda i: abs(SWING[i] - turn))
            picture = pictures[step]
        screen.blit(picture, picture.get_rect(center=(x, y)))

    def _rod(self, screen: pygame.Surface, a, b, width: float) -> None:
        thick = max(2, self.px(width))
        pygame.draw.line(screen, STEEL_DARK, a, b, thick)
        pygame.draw.line(screen, STEEL_LIGHT, a, b, max(1, thick // 3))


# -- the stage -------------------------------------------------------------------


def _cone_svg(w: int, h: int, x0: float, x1: float, y1: float, spread: float, color: Color) -> str:
    """A spotlight from above the window at `x0`, falling on (x1, y1)."""
    top = spread * 0.12
    beam: list[art.Point] = [(x0 - top, -4), (x0 + top, -4), (x1 + spread, y1), (x1 - spread, y1)]
    pale = art.mix(color, art.WHITE, 0.45)
    defs = art.linear("c", x0, 0, x1, y1, [(0, pale, 0.62), (0.6, color, 0.3), (1, color, 0.16)])
    defs += art.radial("f", x1, y1, spread, [(0, pale, 0.75), (1, color, 0.12)])
    pool = (
        f'<ellipse cx="{x1:.1f}" cy="{y1:.1f}" rx="{spread:.1f}" ry="{spread * 0.2:.1f}" '
        'fill="url(#f)"/>'
    )
    return art.doc(w, h, art.poly(beam, "url(#c)") + pool, defs)


def dark_stages(size: tuple[int, int], text: ui.Text, kit: Kit, lit: pygame.Surface) -> list:
    """The stage with the house lights down, then with one, two, three and four
    counts' worth of spotlights on. `lit` is the stage in full light."""
    w, h = size
    px = text.px
    dark = lit.copy()
    dark.fill((30, 26, 62), special_flags=pygame.BLEND_RGB_MULT)
    stages = [dark]
    for count in (1, 2, 3, 4):
        stage = stages[-1].copy()
        for spot in KIT:
            if spot.lit != count:
                continue
            x, _y = kit.at[spot.lane]
            start = x + (px(230) if x < w / 2 else -px(230))
            foot = h - px(34)
            cone = _cone_svg(w, h, start, x, foot, px(spot.size * 0.55), LANE_COLORS[spot.lane])
            stage.blit(svg.rasterise(cone, size), (0, 0))
        if count == 4:  # the last one falls on the empty middle: someone is coming
            cone = _cone_svg(w, h, w / 2, w / 2, h - px(70), px(300), theme.ICE)
            stage.blit(svg.rasterise(cone, size), (0, 0))
        stages.append(stage)
    return stages


def shade(size: tuple[int, int], depth: int) -> pygame.Surface:
    """Night rising from the foot of the window, for the words there to stand on."""
    column = pygame.Surface((1, max(2, depth)), pygame.SRCALPHA)
    for y in range(depth):
        column.set_at((0, y), (*theme.NIGHT, round(225 * min(1.0, 1.5 * y / depth) ** 1.3)))
    return pygame.transform.scale(column, (size[0], depth))


def gong_svg(d: int) -> str:
    """The big cymbal behind the mascot, seen from the front: printed gold, with
    light sweeping round it and a dark keyline."""
    r = d / 2
    edge = r * 0.035
    body = f'<circle cx="{r}" cy="{r}" r="{r:.1f}" fill="#ffffff"/>'
    body += f'<circle cx="{r}" cy="{r}" r="{r - edge:.1f}" fill="{art.hexc(art.INK)}"/>'
    body += f'<circle cx="{r}" cy="{r}" r="{r - 1.7 * edge:.1f}" fill="{art.hexc(art.GOLD)}"/>'
    inside = r - 1.7 * edge
    for a, wide, tone in (
        (-0.95, 0.3, 0.62),
        (2.19, 0.3, 0.62),
        (0.5, 0.2, -0.12),
        (3.64, 0.2, -0.12),
    ):
        fan = [
            (r + inside * math.cos(a + wide * k / 6), r + inside * math.sin(a + wide * k / 6))
            for k in range(-6, 7)
        ]
        body += art.poly([(r, r), *fan], art.hexc(art.shade(art.GOLD, tone)), opacity=0.8)
    for k in (0.9, 0.82, 0.74, 0.66, 0.58, 0.5):
        body += (
            f'<circle cx="{r}" cy="{r}" r="{inside * k:.1f}" fill="none" '
            f'stroke="{art.hexc(art.ORANGE)}" stroke-width="{r * 0.008:.2f}" opacity="0.55"/>'
        )
    return art.doc(d, d, body)


# -- the count-in ----------------------------------------------------------------

APART, TOGETHER = 66, 44  # how the sticks lie before and at a click, degrees


class Sticks:
    """Two big drumsticks that click together."""

    STEPS = 8

    def __init__(self, side: int) -> None:
        self.side = side
        self._right = []
        for i in range(self.STEPS):
            angle = APART + (TOGETHER - APART) * i / (self.STEPS - 1)
            self._right.append(svg.render(art.stick_svg(angle), (side, side)))
        self._left = [pygame.transform.flip(s, True, False) for s in self._right]

    def draw(self, screen: pygame.Surface, at: tuple[int, int], closed: float) -> None:
        """Crossed at `at`; `closed` is 0 with the sticks apart, 1 as they click."""
        i = round(max(0.0, min(1.0, closed)) * (self.STEPS - 1))
        gap = round(self.side * (0.1 + 0.2 * (1 - closed)))  # tips past each other at the click
        x, y = at
        lift = round(self.side * 0.2)
        # the right stick leans in from the lower right, its tip over the left one
        screen.blit(self._left[i], (x + round(self.side * 0.3) - gap - self.side, y - lift))
        screen.blit(self._right[i], (x - round(self.side * 0.3) + gap, y - lift))


# -- confetti --------------------------------------------------------------------

PAPER: tuple[Color, ...] = (
    theme.YELLOW, theme.VERMILION, theme.WHITE, theme.CYAN, theme.PINK, art.GREEN,
)  # fmt: skip
TURNS = 10  # how many pictures there are of a piece tumbling over
DRAG = 1.7


@dataclass(frozen=True)
class Scrap:
    """One piece of paper. Lengths are design pixels, times are seconds."""

    x: float  # where it starts, across the window (0 to 1)
    y: float  # how long before it starts, for rain: a share of the way down
    vx: float
    vy: float
    fall: float  # how fast it sinks once it has slowed down
    phase: float
    spin: float
    color: int


class Confetti:
    """Two cannon shots from the bottom corners, then a light rain that never ends."""

    def __init__(self, size: tuple[int, int], text: ui.Text, seed: int = 7) -> None:
        self.size = size
        self.scale = text.scale
        rng = random.Random(seed)
        self.shot = []
        for i in range(130):
            left = i % 2 == 0
            angle, speed = rng.uniform(0.9, 1.42), rng.uniform(620, 1950)
            vx = speed * math.cos(angle) * (1 if left else -1)
            self.shot.append(
                Scrap(-0.01 if left else 1.01, 0, vx * 1.5, -speed * math.sin(angle),
                      rng.uniform(110, 230), rng.uniform(0, math.tau), rng.uniform(5, 13),
                      rng.randrange(len(PAPER)))
            )  # fmt: skip
        self.rain = [
            Scrap(rng.random(), rng.random(), 0, 0, rng.uniform(60, 130),
                  rng.uniform(0, math.tau), rng.uniform(3, 7), rng.randrange(len(PAPER)))
            for _ in range(44)
        ]  # fmt: skip
        self._sprites = [self._tumble(color) for color in PAPER]

    def _tumble(self, color: Color) -> list[pygame.Surface]:
        long, short = 17 * self.scale, 10 * self.scale
        side = math.ceil(math.hypot(long, short)) + 2
        out = []
        for i in range(TURNS):
            a = math.pi * i / TURNS
            flat = math.cos(a)  # face on, edge on, then its darker back
            tone = color if flat >= 0 else art.shade(color, -0.16)
            ux, uy = math.cos(0.6 + a), math.sin(0.6 + a)
            half, thin = long / 2, max(0.8, short / 2 * abs(flat))
            corners = [
                (side / 2 + ux * half * p - uy * thin * q, side / 2 + uy * half * p + ux * thin * q)
                for p, q in ((-1, -1), (1, -1), (1, 1), (-1, 1))
            ]
            body = art.poly(corners, art.hexc(tone))
            out.append(svg.rasterise(art.doc(side, side, body), (side, side)))
        return out

    def _blit(self, screen: pygame.Surface, s: Scrap, x: float, y: float, t: float) -> None:
        sprite = self._sprites[s.color][int(s.phase * 3 + s.spin * t) % TURNS]
        screen.blit(sprite, (round(x), round(y)))

    def draw_rain(self, screen: pygame.Surface, age: float) -> None:
        """The falling paper `age` seconds after the cannons went off."""
        w, h = self.size
        k = self.scale
        for s in self.rain:
            y = k * s.fall * age - s.y * h
            if y > -20 * k:
                y = (y + 20 * k) % (h + 40 * k) - 20 * k
                sway = 26 * math.sin(s.phase + age * 1.3)
                self._blit(screen, s, w * s.x + k * sway, y, age)

    def draw_shot(self, screen: pygame.Surface, age: float) -> None:
        """The paper out of the cannons, fired `age` seconds ago."""
        if not 0 <= age < 9:
            return
        w, h = self.size
        k = self.scale
        slow = (1 - math.exp(-DRAG * age)) / DRAG
        for s in self.shot:
            y = h + k * (s.fall * age + (s.vy - s.fall) * slow)
            if y <= h:
                sway = 16 * math.sin(s.phase + age * 3) * min(1.0, age)
                self._blit(screen, s, w * s.x + k * (s.vx * slow + sway), y, age)
