"""How an exercise is played, as a moving picture: the drums it uses, a stick in
each hand (and the feet) striking them in time, and its sticking written out
below with the stroke being played lit.

Everything follows one number, the tick within the excerpt (`warmups.excerpt`),
so the picture is always at the chosen tempo. With reduced motion there is no
tick: the sticks wait over their first drums and the sticking is only written.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import pygame

from drumgame.chart.model import Note, TimedNote
from drumgame.chart.warmups import BAR, RES, Exercise, excerpt, hands_hint
from drumgame.game import art, svg, ui
from drumgame.game.highway import foot_svg, pad_svg
from drumgame.game.results_view import LANE_NAMES
from drumgame.game.sticking import Badges, Stroke, strokes_of
from drumgame.lanes import PEDAL_LANES

# Where each drum stands, seen from the stool, as shares of the picture.
SPOTS = {
    "crash_l": (0.2, 0.27), "hihat": (0.1, 0.54), "snare": (0.33, 0.62), "tom_hi": (0.41, 0.3),
    "tom_mid": (0.59, 0.3), "crash_r": (0.8, 0.27), "ride": (0.9, 0.54), "tom_floor": (0.7, 0.62),
    "hh_pedal": (0.15, 0.88), "kick": (0.52, 0.85),
}  # fmt: skip
PAD_W = 104
SOLO = 1.45  # how much bigger everything is for a drum with the picture to itself
SOLO_W = 310
STICK = 126  # design pixels: how big the drumstick's square is
GRIP = 0.78  # how far down the stick the hand holds it
LIFT = 54  # how high the tip goes before an accent
LOW = 0.32  # and before a ghost note, as a share of that
DOWN_S, UP_S = 0.13, 0.2  # the longest a stroke takes to fall, and to rebound
MOVE_S = 0.3  # and to reach the next drum
FLASH_S = 0.2  # a struck drum stays lit this long
ROW_H = 60
NOTE_ALPHA = 150  # strokes of the row that are not being played


@dataclass(frozen=True)
class Hit:
    tick: int
    lane: str
    ghost: bool


def hand_hits(notes: list[Note]) -> dict[str, list[Hit]]:
    """What each hand does. Notes that leave the hand open take turns."""
    out: dict[str, list[Hit]] = {"R": [], "L": []}
    turn = 0
    for n in notes:
        if n.lane in PEDAL_LANES:
            continue
        hand = n.hand or "RL"[turn % 2]
        turn += not n.hand
        out[hand].append(Hit(n.tick, n.lane, n.ghost))
    return {hand: hits for hand, hits in out.items() if hits}


def swing(
    hits: list[Hit], tick: float, length: int, tick_s: float
) -> tuple[Hit, Hit, float, float]:
    """Where a hand is at `tick` of a loop: the hit it comes from, the one it goes
    to, how far along the way it is (0 to 1), and how high (1 before an accent)."""
    after = next((i for i, h in enumerate(hits) if h.tick > tick), None)
    to = hits[after or 0]
    come = hits[(after or 0) - 1]
    since = (tick - come.tick) % length * tick_s
    until = (to.tick - tick) % length * tick_s or length * tick_s
    gap = since + until
    peak = LOW if to.ghost else 1.0
    up = ui.ease_out(since / min(gap / 2, UP_S))
    fall = max(0.0, 1 - until / min(gap / 2, DOWN_S))
    way = min(1.0, since / min(gap * 0.7, MOVE_S))
    return come, to, way * way * (3 - 2 * way), peak * min(up, 1 - fall * fall)


class Lesson:
    """The picture for one exercise at a time."""

    def __init__(self, text: ui.Text, reduce_motion: bool = False) -> None:
        self.text = text
        self.reduce_motion = reduce_motion
        self.badges = Badges(text)
        self._name = ""
        self._bpm = 0.0
        self._from = (0.0, 0.0)  # a moment, and the tick it was at then
        self._notes: list[Note] = []
        self._length = BAR
        self._hands: dict[str, list[Hit]] = {}
        self._strokes: list[Stroke] = []

    def show(self, ex: Exercise, bpm: float, now: float) -> None:
        """Turn to `ex`, from its start, or carry on with it at a new tempo."""
        if ex.name != self._name:
            self._name = ex.name
            self._notes, self._length = excerpt(ex)
            self._hands = hand_hits(self._notes)
            self._strokes = strokes_of(
                TimedNote(n.tick, n.lane, n.ghost, hand=n.hand) for n in self._notes
            )
            self._from = (now, 0.0)
        elif bpm != self._bpm:
            self._from = (now, self.tick(now))
        self._bpm = bpm

    def tick(self, now: float) -> float:
        """The tick of the excerpt being played."""
        start, tick = self._from
        return (tick + (now - start) * self._bpm * RES / 60) % self._length

    @property
    def rows(self) -> int:
        """Rows of sticking under the picture: one a bar, none for the pad check."""
        return self._length // BAR if self._length % BAR == 0 else 0

    def draw(self, screen: pygame.Surface, rect: pygame.Rect, ex: Exercise, bpm: float,
             now: float) -> None:  # fmt: skip
        self.show(ex, bpm, now)
        px = self.text.px
        tick = None if self.reduce_motion else self.tick(now)
        foot = self.rows * px(ROW_H + 6) if self.rows else px(34)
        stage = pygame.Rect(rect.left, rect.top, rect.width, rect.height - foot - px(6))
        art.well(screen, stage, self.text.scale)
        before = screen.get_clip()
        screen.set_clip(stage.inflate(-px(4), -px(4)).clip(before))
        words = hands_hint(ex)
        room = stage.inflate(-px(16), -px(20))
        room.height -= px(24) if words else 0
        self._draw_stage(screen, room, tick)
        screen.set_clip(before)
        if words:
            self.text.draw(screen, words, ui.CAPTION, (stage.centerx, stage.bottom - px(6)),
                           ui.TEXT_DIM, "midbottom")  # fmt: skip
        if not self.rows:
            lane = max((n for n in self._notes if n.tick <= (tick or 0)), key=lambda n: n.tick).lane
            self.text.draw(screen, "Each pad in turn" if tick is None else LANE_NAMES[lane],
                           ui.BODY, (rect.centerx, rect.bottom - px(17)), ui.TEXT, "center",
                           display=True)  # fmt: skip
        for i in range(self.rows):
            row = pygame.Rect(rect.left, stage.bottom + px(6) + i * px(ROW_H + 6), rect.width,
                              px(ROW_H))  # fmt: skip
            self._draw_row(screen, row, i * BAR, tick)

    # -- the drums and the hands -----------------------------------------------

    def _draw_stage(self, screen: pygame.Surface, room: pygame.Rect, tick: float | None) -> None:
        px = self.text.px
        lanes = {n.lane for n in self._notes}
        solo = len(lanes) == 1
        tick_s = 60 / (self._bpm * RES)
        spots = {
            lane: room.center
            if solo
            else (room.left + round(room.width * x), room.top + round(room.height * y))
            for lane, (x, y) in SPOTS.items()
        }
        pad_w = px(SOLO_W if solo else PAD_W)
        size = SOLO if solo else 1.0
        pad_size = (pad_w, round(pad_w * (0.62 if solo else 0.82)))
        ages: dict[str, tuple[float, bool]] = {}  # lane -> seconds since its last hit
        if tick is not None:
            for n in self._notes:
                age = (tick - n.tick) % self._length * tick_s
                if n.lane not in ages or age < ages[n.lane][0]:
                    ages[n.lane] = (age, n.ghost)
        for lane in sorted(lanes if solo else SPOTS, key=lambda name: name not in PEDAL_LANES):
            pad = svg.render(pad_svg(lane, *pad_size, False, self.text.scale), pad_size)
            box = pad.get_rect(center=spots[lane])
            if lane not in lanes:  # there for the look of a kit
                pad = pad.copy()
                pad.set_alpha(48)
            screen.blit(pad, box)
            age, ghost = ages.get(lane, (FLASH_S, False))
            if age < FLASH_S:
                k = 1 - age / FLASH_S
                lit = svg.render(pad_svg(lane, *pad_size, True, self.text.scale), pad_size).copy()
                lit.set_alpha(round(255 * k * (0.4 if ghost else 1.0)))
                screen.blit(lit, box)
                if not ghost and lane not in PEDAL_LANES:  # an accent rings out
                    ring = box.inflate(round(px(26) * (1 - k)), round(px(18) * (1 - k)))
                    pygame.draw.ellipse(screen, art.mix(ui.WELL, art.WHITE, k), ring, max(1, px(3)))
        for lane in PEDAL_LANES:
            if lane in lanes:
                age, _ = ages.get(lane, (math.inf, False))
                self._draw_foot(screen, lane, spots[lane], ui.ease_out(age / UP_S))
        for hand, hits in self._hands.items():
            if tick is None:
                come, to, way, height = hits[0], hits[0], 1.0, 0.7
            else:
                come, to, way, height = swing(hits, tick, self._length, tick_s)
            side = 1 if hand == "R" else -1
            (x0, y0), (x1, y1) = spots[come.lane], spots[to.lane]
            # the two sticks land side by side, not on the same spot
            apart = side * px(20) * size
            lift = height * px(LIFT) * size
            tip = (x0 + (x1 - x0) * way + apart, y0 + (y1 - y0) * way - lift)
            # the hand stays nearer the middle than the drum it reaches for
            middle = room.centerx + side * px(75) * size
            hand_x = middle + (tip[0] - room.centerx) * 0.55
            angle = math.degrees(math.atan2(px(105) * size * (1 - 0.5 * height), hand_x - tip[0]))
            struck = tick is not None and (tick - come.tick) % self._length * tick_s < 0.1
            named = any(n.hand for n in self._notes)
            self._draw_stick(screen, tip, angle, hand if named else "", struck, size)

    def _draw_stick(self, screen: pygame.Surface, tip: tuple[float, float], angle: float,
                    hand: str, struck: bool, size: float) -> None:  # fmt: skip
        """A drumstick with its tip at `tip`, its other end `angle` degrees below
        level; a disc with the hand's letter holds it."""
        px = self.text.px
        box = px(STICK * size)
        turn = math.radians(angle - 45)
        stick = pygame.transform.rotozoom(art.stick_surface(box, 45.0), 45 - angle, 1.0)
        # the tip's place against the middle of the picture, before and after turning
        dx = (art.STICK_TIP[0] / art.STICK_BOX - 0.5) * box
        dy = (art.STICK_TIP[1] / art.STICK_BOX - 0.5) * box
        cx = tip[0] - (dx * math.cos(turn) - dy * math.sin(turn))
        cy = tip[1] - (dx * math.sin(turn) + dy * math.cos(turn))
        screen.blit(stick, stick.get_rect(center=(round(cx), round(cy))))
        reach = box * GRIP
        at = (round(tip[0] + reach * math.cos(math.radians(angle))),
              round(tip[1] + reach * math.sin(math.radians(angle))))  # fmt: skip
        self.badges.draw(screen, hand, px(38 * size), at, lit=struck)

    def _draw_foot(self, screen: pygame.Surface, lane: str, at: tuple[int, int],
                   up: float) -> None:  # fmt: skip
        """A footprint on its pedal: down on the hit, then up again."""
        px, left = self.text.px, lane == "hh_pedal"
        h, color = px(56), ui.LANE_COLORS[lane]
        body = foot_svg(h / 2, h / 2, h * 0.98, art.shade(color, -0.7), left)
        body += foot_svg(h / 2, h / 2, h * 0.86, art.shade(color, 0.6), left)
        foot = svg.render(art.doc(h, h, body), (h, h))
        screen.blit(foot, foot.get_rect(center=(at[0], at[1] - round(px(12) * up))))

    # -- the sticking ----------------------------------------------------------

    def _draw_row(self, screen: pygame.Surface, row: pygame.Rect, start: int,
                  tick: float | None) -> None:  # fmt: skip
        """One bar of the sticking, its beats marked, with a playhead running over it."""
        px = self.text.px
        art.well(screen, row, self.text.scale)
        inner = row.inflate(-px(6), -px(6))
        step = inner.width / 16

        def x_at(t: float) -> int:
            return round(inner.left + step / 2 + (t - start) / BAR * inner.width)

        for beat in range(4):
            x = x_at(start + beat * RES) - round(step / 2)
            if beat:
                pygame.draw.line(screen, ui.BEAT_LINE, (x, inner.top), (x, inner.bottom))
        here = tick is not None and start <= tick < start + BAR
        if here and tick is not None:
            x = min(x_at(tick), inner.right - 1)
            pygame.draw.line(screen, ui.HIT_LINE, (x, inner.top), (x, inner.bottom),
                             max(2, px(3)))  # fmt: skip
        strokes = [s for s in self._strokes if start <= s.time < start + BAR]
        latest = max((s.time for s in strokes if here and s.time <= (tick or 0)), default=None)
        for s in strokes:
            lit = s.time == latest
            alpha = 255 if lit or tick is None else NOTE_ALPHA
            self.badges.stroke(screen, s, x_at(s.time), inner, alpha, lit, round(step))
