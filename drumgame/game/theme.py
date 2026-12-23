"""The look behind every screen: liquid pop art, bands of cobalt, white, orange
and yellow that flow slowly like marbled paint (the pieces that sit on it are
in art.py; this is the palette, the backdrop and the motion helpers).

The marbling is one scalar field, a few sines bent by each other, stored as an
8-bit picture whose palette is the colour bands. Making it flow is only
rotating that palette, so a frame costs a single blit at any window size.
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

# The marbling's colour bands: where each starts (0 to 1, wrapping) and its colour.
BANDS: tuple[tuple[float, Color], ...] = (
    (0.00, COBALT), (0.22, WHITE), (0.265, SKY), (0.38, COBALT), (0.57, (12, 16, 132)),
    (0.63, WHITE), (0.68, VERMILION), (0.81, YELLOW), (0.85, WHITE), (0.89, ICE), (0.93, COBALT),
)  # fmt: skip
# The same bands for a `calm` backdrop: blues close together, a touch of orange.
CALM: tuple[Color, ...] = (
    (18, 28, 176), (74, 128, 246), (38, 78, 222), (18, 28, 176), (10, 14, 104),
    (74, 128, 246), (232, 74, 24), (255, 176, 0), (74, 128, 246), (38, 78, 222), (18, 28, 176),
)  # fmt: skip
FLOW_S = 80.0  # seconds for the bands to flow through once
FIELD_STEP = 4  # the field is worked out on every 4th pixel and interpolated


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


def _marble(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """The field at (x, y), in window heights from the centre."""
    for amount, freq, phase in ((0.34, 2.1, 0.4), (0.2, 3.7, 1.9), (0.09, 6.3, 4.0)):
        x, y = (
            x + amount * np.sin(freq * y + phase),
            y + amount * np.sin(freq * 1.1 * x + phase * 1.7),
        )
    return 0.62 * (1.15 * np.sin(1.7 * x + 0.6) + 0.9 * np.cos(2.3 * y - 0.4) + 0.55 * x)


@lru_cache(maxsize=4)
def marble_index(w: int, h: int) -> np.ndarray:
    """The field as palette indexes, shaped (w, h) as pygame wants it."""
    gw, gh = w // FIELD_STEP + 2, h // FIELD_STEP + 2
    ys, xs = np.mgrid[0:gh, 0:gw].astype(np.float32) * FIELD_STEP
    coarse = _marble((xs - w / 2) / h, (ys - h / 2) / h)
    # bilinear: down the columns first, then along the rows
    fy, fx = np.arange(h) / FIELD_STEP, np.arange(w) / FIELD_STEP
    iy, ix = fy.astype(int), fx.astype(int)
    ty, tx = (fy - iy)[:, None], (fx - ix)[None, :]
    rows = coarse[iy] * (1 - ty) + coarse[iy + 1] * ty
    field = rows[:, ix] * (1 - tx) + rows[:, ix + 1] * tx
    return ((field % 1.0) * 256).astype(np.uint8).T


def band_palette(shift: float, calm: bool = False) -> list[Color]:
    """The 256 palette entries with the bands moved on by `shift` (0 to 1). An
    entry a band edge falls inside is a blend, so edges are smooth and creep
    instead of jumping."""
    colors = CALM if calm else tuple(c for _p, c in BANDS)
    starts = [p * 256 for p, _c in BANDS]
    out: list[Color] = []
    for i in range(256):
        lo = (i + shift * 256) % 256
        band = max(j for j, s in enumerate(starts) if s <= lo)
        end = starts[band + 1] if band + 1 < len(starts) else 256.0
        over = max(0.0, lo + 1 - end)
        out.append(mix(colors[band], colors[(band + 1) % len(colors)], over))
    return out


class Backdrop:
    """The marbled backdrop for one window size.

    `calm` swaps the bright bands for quieter blues, for screens where the eye
    has to stay on something else (the play screen)."""

    def __init__(self, size: tuple[int, int], calm: bool = False) -> None:
        self.size = size
        self.calm = calm
        self._paint = pygame.Surface(size, 0, 8)
        self._paint.set_palette(band_palette(0.0, self.calm))
        pygame.surfarray.blit_array(self._paint, marble_index(*size))
        still = pygame.Surface(size)
        still.blit(self._paint, (0, 0))
        self._still = still.convert() if pygame.display.get_surface() else still

    def draw(self, screen: pygame.Surface, t: float = 0.0) -> None:
        if t == 0.0:
            screen.blit(self._still, (0, 0))
        else:
            self._paint.set_palette(band_palette((t / FLOW_S) % 1.0, self.calm))
            screen.blit(self._paint, (0, 0))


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
