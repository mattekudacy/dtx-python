"""The look behind every screen: a live show drawn as a pop-art poster. Stage
lights fan out from behind the performer over a printed dot pattern, and the
crowd stands along the bottom with its hands up. (The pieces that sit on it are
in art.py; this is the palette, the backdrop and the motion helpers.)

The lights are one field, the angle around the stage, stored as an 8-bit
picture whose palette is the light colours. Sweeping them is only rotating that
palette, so a frame costs a blit for the lights and one for the crowd.
`draw(screen, 0.0)` is always the same still frame, which is how reduced
motion and the play screen get a backdrop that does not move.

Lane colours live in ui.py: they carry meaning.
"""

from __future__ import annotations

import math
from functools import lru_cache
from itertools import pairwise

import numpy as np
import pygame

from drumgame.game import svg
from drumgame.game.ui import Color, mix

NIGHT: Color = (8, 8, 44)  # the veil over a paused or finished game
COBALT: Color = (22, 38, 226)
SKY: Color = (84, 178, 255)
ICE: Color = (150, 214, 255)
WHITE: Color = (255, 255, 255)
VERMILION: Color = (255, 84, 24)
YELLOW: Color = (255, 210, 0)
CYAN: Color = (60, 214, 255)
PINK: Color = (255, 50, 140)
GOLD: Color = YELLOW
TEXT_GLOW: Color = WHITE  # titles on the indigo panels

# One fan of lights: where each colour starts (0 to 1, wrapping).
BEAMS: tuple[tuple[float, Color], ...] = (
    (0.00, (14, 20, 128)), (0.14, COBALT), (0.27, (44, 116, 255)), (0.33, COBALT),
    (0.46, (14, 20, 128)), (0.60, COBALT), (0.70, VERMILION), (0.79, YELLOW), (0.82, COBALT),
)  # fmt: skip
# The same fan for a `calm` backdrop: the lights turned down.
CALM: tuple[Color, ...] = (
    (10, 14, 92), (16, 26, 150), (28, 66, 190), (16, 26, 150),
    (10, 14, 92), (16, 26, 150), (24, 48, 176), (40, 92, 214), (16, 26, 150),
)  # fmt: skip
FANS = 4  # how many times the fan repeats around the circle
STEPS = 128  # palette entries for the fan; the other 128 are the same under a dot
SWEEP_S = 48.0  # seconds for one light to take the next one's place
STAGE = (0.5, 0.66)  # where the lights come from, as a share of the window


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


@lru_cache(maxsize=6)
def beam_index(w: int, h: int, stage: tuple[float, float] = STAGE) -> np.ndarray:
    """The lights as palette indexes, shaped (w, h) as pygame wants it: the
    angle around `stage`, plus STEPS where a printed dot falls. The dots grow
    away from the stage, so the light falls off."""
    x = np.arange(w, dtype=np.float32)[:, None] - w * stage[0]
    y = np.arange(h, dtype=np.float32)[None, :] - h * stage[1]
    turn = np.arctan2(y, x) / (2 * math.pi) * FANS
    index = np.minimum((turn % 1.0) * STEPS, STEPS - 1).astype(np.uint8)
    cell = max(4.0, h / 52)
    u, v = (x + y) / cell, (x - y) / cell  # the dots run diagonally
    off = np.hypot(u - np.round(u), v - np.round(v))
    size = 0.52 * np.clip(np.hypot(x, y) / h - 0.25, 0.0, 0.85)
    return index + (off < size).astype(np.uint8) * STEPS


def beam_palette(shift: float, calm: bool = False) -> list[Color]:
    """The 256 palette entries with the lights moved on by `shift` (0 to 1). An
    entry an edge falls inside is a blend, so edges creep instead of jumping."""
    colors = CALM if calm else tuple(c for _p, c in BEAMS)
    starts = [p * STEPS for p, _c in BEAMS]
    out: list[Color] = []
    for i in range(STEPS):
        lo = (i + shift * STEPS) % STEPS
        band = max(j for j, s in enumerate(starts) if s <= lo)
        end = starts[band + 1] if band + 1 < len(starts) else float(STEPS)
        over = max(0.0, lo + 1 - end)
        out.append(mix(colors[band], colors[(band + 1) % len(colors)], over))
    return out + [mix(c, (6, 8, 80), 0.34) for c in out]


class Backdrop:
    """The show behind a screen, for one window size.

    `calm` turns the lights down, for screens where the eye has to stay on
    something else (the play screen). `stage` is where the lights come from."""

    def __init__(
        self, size: tuple[int, int], calm: bool = False, stage: tuple[float, float] = STAGE
    ) -> None:
        self.size = size
        self.calm = calm
        w, h = size
        self._paint = pygame.Surface(size, 0, 8)
        self._paint.set_palette(beam_palette(0.0, calm))
        pygame.surfarray.blit_array(self._paint, beam_index(w, h, stage))
        # the crowd's picture is five times as wide as tall
        cw = max(w, h)
        self._crowd = svg.load("crowd", (cw, cw // 5))
        still = pygame.Surface(size)
        still.blit(self._paint, (0, 0))
        still.blit(self._crowd, ((w - cw) // 2, h - cw // 5))
        self._still = still.convert() if pygame.display.get_surface() else still

    def draw(self, screen: pygame.Surface, t: float = 0.0, jump: float | None = None) -> None:
        """The show at time `t`. `jump` (0 to 1) says how high the crowd is off
        the ground, for a screen that moves it to music."""
        if t == 0.0:
            screen.blit(self._still, (0, 0))
            return
        w, h = self.size
        self._paint.set_palette(beam_palette((t / SWEEP_S) % 1.0, self.calm))
        screen.blit(self._paint, (0, 0))
        cw, ch = self._crowd.get_size()
        up = abs(math.sin(t * math.pi)) if jump is None else jump  # the crowd bounces
        hop = round(h * 0.012 * up)
        screen.blit(self._crowd, ((w - cw) // 2, h - ch + round(h * 0.012) - hop))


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
