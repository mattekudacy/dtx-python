"""The cyberpunk look: a neon palette, an animated synthwave backdrop, glow and
skewed panels. Everything is drawn with pygame and cached per window size, so
a menu frame is a blit plus a few lines.

The play, pause and results screens use it too, over a still backdrop so the
notes are what moves. Lane colours stay as they are: they carry meaning.
"""

from __future__ import annotations

import math
from itertools import pairwise

import pygame

from drumgame.game.ui import Color, mix

CYAN: Color = (70, 235, 255)
PINK: Color = (255, 70, 200)
YELLOW: Color = (255, 214, 70)
VIOLET: Color = (150, 90, 255)
SKY_TOP: Color = (8, 3, 22)
SKY_MID: Color = (36, 9, 74)
HAZE: Color = (176, 34, 150)  # the glow at the horizon
FLOOR_TOP: Color = (26, 6, 54)
FLOOR_BOTTOM: Color = (10, 3, 26)
CARD: Color = (14, 8, 34)  # panel fill, drawn with some transparency
CARD_EDGE: Color = (96, 70, 170)
TEXT_GLOW: Color = (255, 232, 255)

HORIZON = 0.56  # where the floor starts, as a share of the height
GRID_LINES_V = 18
GRID_LINES_H = 11
GRID_SPEED = 0.12  # floor lines rise toward you this many spacings per second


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


class Backdrop:
    """Violet sky fading to a magenta horizon over a perspective grid that
    slowly scrolls toward the viewer. Built once per size; `draw` is cheap."""

    def __init__(self, size: tuple[int, int]) -> None:
        self.size = size
        w, h = size
        self.horizon = round(h * HORIZON)
        hz = HORIZON
        base = gradient(
            size,
            [
                (0.0, SKY_TOP), (hz * 0.55, SKY_MID), (hz, HAZE), (hz + 0.004, FLOOR_TOP),
                (1.0, FLOOR_BOTTOM),
            ],
        )  # fmt: skip
        grid = pygame.Surface(size, pygame.SRCALPHA)
        vx = w / 2
        spread = w * 1.6  # how far apart the lines are at the bottom edge
        for i in range(GRID_LINES_V + 1):
            xb = vx + (i / GRID_LINES_V - 0.5) * spread
            pygame.draw.line(grid, (*PINK, 110), (vx, self.horizon), (xb, h), max(1, h // 540))
        base.blit(grid, (0, 0))
        glow = pygame.Surface((w, max(2, h // 12)), pygame.SRCALPHA)  # the horizon's bloom
        for y in range(glow.get_height()):
            k = 1 - y / glow.get_height()
            pygame.draw.line(glow, (*HAZE, round(90 * k * k)), (0, y), (w, y))
        base.blit(glow, (0, self.horizon - glow.get_height() // 2))
        pygame.draw.line(
            base, mix(HAZE, TEXT_GLOW, 0.5), (0, self.horizon), (w, self.horizon), max(1, h // 360)
        )
        self._base = base

    def draw(self, screen: pygame.Surface, t: float = 0.0) -> None:
        w, h = self.size
        screen.blit(self._base, (0, 0))
        span = h - self.horizon
        phase = (t * GRID_SPEED) % 1.0
        width = max(1, h // 540)
        for i in range(GRID_LINES_H):
            u = (i + phase) / GRID_LINES_H  # 0 at the horizon, 1 at the bottom
            y = self.horizon + span * u**2.4
            fade = min(1.0, u * 2.2)
            pygame.draw.line(
                screen,
                mix(FLOOR_TOP, PINK, 0.15 + 0.55 * fade),
                (0, round(y)),
                (w, round(y)),
                width,
            )


# -- glow and skewed shapes ---------------------------------------------------

_glow_cache: dict[tuple, pygame.Surface] = {}


def glow(
    target: pygame.Surface,
    rect: pygame.Rect,
    color: Color,
    spread: int,
    strength: float = 1.0,
    skew: int = 0,
) -> None:
    """A soft halo of `color` around `rect` (or the parallelogram `skew` makes of
    it), added to what is already there."""
    spread = max(2, spread)
    key = (rect.size, color, spread, skew)
    halo = _glow_cache.get(key)
    if halo is None:
        if len(_glow_cache) > 200:
            _glow_cache.clear()
        big = pygame.Surface((rect.w + 2 * spread, rect.h + 2 * spread))
        shape = pygame.Rect(spread, spread, rect.w, rect.h)
        if skew:
            pygame.draw.polygon(big, color, skew_points(shape, skew))
        else:
            pygame.draw.rect(big, color, shape, border_radius=spread // 2)
        small = pygame.transform.smoothscale(
            big, (max(1, big.get_width() // 6), max(1, big.get_height() // 6))
        )
        halo = pygame.transform.smoothscale(small, big.get_size())
        _glow_cache[key] = halo
    origin = (rect.x - spread, rect.y - spread)
    if strength >= 0.999:
        target.blit(halo, origin, special_flags=pygame.BLEND_RGB_ADD)
    else:
        dim = halo.copy()
        dim.fill((round(255 * strength),) * 3, special_flags=pygame.BLEND_RGB_MULT)
        target.blit(dim, origin, special_flags=pygame.BLEND_RGB_ADD)


def skew_points(rect: pygame.Rect, skew: int) -> list[tuple[int, int]]:
    """A parallelogram leaning right: the top edge is shifted `skew` pixels right."""
    return [
        (rect.left + skew, rect.top), (rect.right, rect.top),
        (rect.right - skew, rect.bottom), (rect.left, rect.bottom),
    ]  # fmt: skip


def skewed(
    target: pygame.Surface,
    rect: pygame.Rect,
    skew: int,
    fill: Color | None = CARD,
    edge: Color | None = CARD_EDGE,
    alpha: int = 215,
    edge_width: int = 2,
) -> None:
    """A filled, outlined parallelogram. `fill` is drawn with `alpha`."""
    pts = skew_points(rect, skew)
    if fill is not None:
        layer = pygame.Surface(rect.size, pygame.SRCALPHA)
        local = [(x - rect.x, y - rect.y) for x, y in pts]
        pygame.draw.polygon(layer, (*fill, alpha), local)
        target.blit(layer, rect.topleft)
    if edge is not None:
        pygame.draw.polygon(target, edge, pts, edge_width)


def neon_card(
    target: pygame.Surface,
    rect: pygame.Rect,
    color: Color,
    skew: int,
    lit: float = 1.0,
    edge_width: int = 2,
) -> None:
    """A skewed card with a neon edge in `color` and a halo; `lit` 0..1 dims both."""
    if lit > 0.05:
        glow(target, rect, color, max(6, rect.height // 3), 0.55 * lit, skew)
    skewed(target, rect, skew, CARD, mix(CARD_EDGE, color, lit), 225, edge_width)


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
