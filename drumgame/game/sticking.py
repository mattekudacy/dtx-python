"""Sticking, written out: which hand plays each stroke of a drill.

A `Stroke` is everything played at one moment. R is a white disc and L a black
one, as on the notes; an accent is bigger than a ghost note, two hands together stand one above
the other, and a foot is a dot in its lane's colour along the bottom, so that a
gap in the hands explains itself. `StickStrip` scrolls the strokes toward a fixed
mark on the play screen.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

import pygame

from drumgame.chart.model import TimedNote
from drumgame.game import art, ui
from drumgame.game.highway import hand_badge
from drumgame.lanes import PEDAL_LANES

STRIP_H = 60
BEAT_W = 136  # a sixteenth is then a little wider than an accent
NOW_AT = 0.22  # where the mark stands, as a share of the strip's width
ACCENT_D, GHOST_D = 34, 24  # one hand
PAIR_D, PAIR_GHOST_D = 25, 18  # two hands together
LIT_S = 0.1  # how long a stroke stays lit once it is played
DIM = 70  # of 255: a stroke that has been played


@dataclass(frozen=True)
class Stroke:
    time: float  # seconds, or ticks where nothing else is known
    hands: tuple[tuple[str, bool], ...]  # ("R", "L" or "" for either; whether a ghost), R first
    feet: tuple[str, ...]  # the pedal lanes


def strokes_of(notes: Iterable[TimedNote]) -> list[Stroke]:
    """`notes` (in time order) gathered into the moments they are played at. A
    note that names no hand counts only where no other note does."""
    out: list[Stroke] = []
    together: list[TimedNote] = []

    def close() -> None:
        if not together:
            return
        named: dict[str, bool] = {}
        for n in together:
            if n.lane not in PEDAL_LANES:
                named[n.hand] = named.get(n.hand, True) and n.ghost  # one full note is enough
        if len(named) > 1:
            named.pop("", None)
        feet = tuple(n.lane for n in together if n.lane in PEDAL_LANES)
        out.append(Stroke(together[0].time, tuple(sorted(named.items(), reverse=True)), feet))

    for n in notes:
        if together and n.time - together[0].time > 1e-6:
            close()
            together = []
        together.append(n)
    close()
    return out


class Badges:
    """R and L in any size, each drawn once."""

    def __init__(self, text: ui.Text) -> None:
        self.text = text
        self._made: dict[tuple[str, int], pygame.Surface] = {}

    def draw(self, surface: pygame.Surface, hand: str, d: int, center: tuple[int, int],
             alpha: int = 255, lit: bool = False) -> None:  # fmt: skip
        d = max(9, d)
        badge = self._made.get((hand, d))
        if badge is None:
            badge = self._made[hand, d] = hand_badge(self.text, hand, d)
        if lit:
            pygame.draw.circle(surface, art.ORANGE, center, d // 2 + max(2, self.text.px(4)))
        badge.set_alpha(alpha)
        surface.blit(badge, badge.get_rect(center=center))

    def stroke(self, surface: pygame.Surface, stroke: Stroke, x: int, box: pygame.Rect,
               alpha: int = 255, lit: bool = False, widest: int | None = None) -> None:  # fmt: skip
        """Draw one stroke at `x` in the row `box`, its badges no wider than `widest`."""
        px = self.text.px
        k = 1.0 if widest is None else min(1.0, widest / px(ACCENT_D))
        pair = len(stroke.hands) > 1
        for i, (hand, ghost) in enumerate(stroke.hands):
            size = (PAIR_GHOST_D if ghost else PAIR_D) if pair else GHOST_D if ghost else ACCENT_D
            y = box.centery - px(2)
            if pair:
                y += px(13) * (2 * i - 1)
            self.draw(surface, hand, round(px(size) * k), (x, y), alpha, lit)
        r = max(2, px(4))
        for i, lane in enumerate(stroke.feet):
            color = art.mix(ui.WELL, ui.LANE_COLORS[lane], alpha / 255)
            at = (x + round((i - (len(stroke.feet) - 1) / 2) * 2.5 * r), box.bottom - r - 1)
            pygame.draw.circle(surface, color, at, r)


class StickStrip:
    """The bar under the pads: what the hands do next, scrolling to the mark."""

    def __init__(self, rect: pygame.Rect, text: ui.Text, notes: Sequence[TimedNote],
                 beat_s: float) -> None:  # fmt: skip
        self.rect = rect
        self.text = text
        self.strokes = strokes_of(notes)
        self._times = [s.time for s in self.strokes]
        self.pps = text.px(BEAT_W) / beat_s  # pixels per second of song
        self.now_x = rect.left + round(rect.width * NOW_AT)
        self.badges = Badges(text)

    def x_at(self, t: float, now: float) -> int:
        """Where a stroke is: on the mark exactly at its time."""
        return self.now_x + round((t - now) * self.pps)

    def draw(self, screen: pygame.Surface, now: float) -> None:
        px, r = self.text.px, self.rect
        art.well(screen, r, self.text.scale)
        inner = r.inflate(-px(6), -px(6))
        before = screen.get_clip()
        screen.set_clip(inner.clip(before))
        pygame.draw.rect(
            screen, (44, 40, 92), (self.now_x - px(20), inner.top, px(40), inner.height)
        )
        pygame.draw.line(screen, ui.HIT_LINE, (self.now_x, inner.top), (self.now_x, inner.bottom),
                         max(1, px(2)))  # fmt: skip
        edge = px(ACCENT_D)
        lo = bisect_left(self._times, now - (self.now_x - r.left + edge) / self.pps)
        hi = bisect_right(self._times, now + (r.right - self.now_x + edge) / self.pps)
        for stroke in reversed(self.strokes[lo:hi]):  # the nearest one is on top
            age = now - stroke.time
            lit = 0 <= age < LIT_S
            self.badges.stroke(screen, stroke, self.x_at(stroke.time, now), inner,
                               255 if lit or age < 0 else DIM, lit)  # fmt: skip
        a = px(7)
        pygame.draw.polygon(screen, ui.HIT_LINE, [
            (self.now_x - a, inner.top), (self.now_x + a, inner.top), (self.now_x, inner.top + a)
        ])  # fmt: skip
        screen.set_clip(before)
        pygame.draw.rect(screen, ui.PANEL_EDGE, r, max(1, px(2)), border_radius=px(5))
