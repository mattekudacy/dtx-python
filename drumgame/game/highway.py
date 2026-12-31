"""Lane and note rendering: a flat highway, as on the arcade machine. Notes are
thin bars that fall straight down their lane onto a yellow line; cymbals carry
a cymbal shape on the bar and pedals a footprint, so a lane reads without its
colour. A note marked for a hand carries an R or an L on that side of its bar.
Sizes are design pixels, scaled through Text.px.

`y_at` is the whole timing model: a note's middle reaches `hit_y` exactly at
the note's time, moving `pps` pixels a second. The shapes riding the bars rock
once a beat, all together, from the song's own time (`beat_phase`), so they
follow the tempo and stand still when the song does. The bar itself never moves.

Everything that does not move (lanes, their patterns, key names, the drum pads
under the line) is drawn once into one surface; a frame is that, the beat
lines, the notes and the hit effects.
"""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from collections.abc import Callable, Sequence

import pygame

from drumgame.chart.model import TimedNote
from drumgame.game import art, svg, ui
from drumgame.game.judge import Judgement
from drumgame.game.ui import JUDGE_COLORS, LANE_COLORS
from drumgame.lanes import PEDAL_LANES, Layout

FLASH_S = 0.16  # pad and beam after a hit
SPARK_S = 0.27  # the burst of light on a hit
SPARK_FRAMES = 10
SPARK_R = 84  # how far its longest streak reaches
POSES = 13  # pictures of a note from one end of its swing to the other
FOOT_SWING = 0.42  # how far a footprint turns either way, in radians
PULSE = 34  # how much brighter the bars get on the beat, of 255
FOOTER_H = 168  # below the hit line: the pads, then room for the gauge
PAD_H = 108  # how much of the footer the pads take
RAIL_W = 8  # the glowing frame down each side
COMBO_SIZE = 150
GLASS = 190  # how solid the lanes stay over a video, of 255
COMBO_Y = 0.2  # where the combo sits, as a share of the way down to the line
NOTE_H = 11
# The disc with the hand's letter: its size, the least that can still be read, and how
# far to its hand's side it sits, as a share of the lane. Hands also differ in shade
# (R white, L black), so neither colour nor reading the letter is needed to tell them.
HAND_D = 27
MIN_HAND_D = 15
HAND_SIDE = 0.2
# The combo jumps the way it does in Drummania: each digit hops in turn, left to
# right, then the word. A new hit starts the wave again from the left.
HOP_H = 17  # how high each one goes
HOP_CURVE = (0.0, 0.6, 0.92, 1.0, 0.8, 0.3, 0.0)  # its height, every 60th of a second
HOP_STAGGER_S = 2 / 60  # how long after its left neighbour each one starts
# A judgement word, as in Drummania: it lands large, settles, holds still, then is
# pressed flat and closes up to nothing. Sizes against its own, every 60th of a second.
WORD_POP = (1.55, 1.4, 1.12, 0.97)
WORD_HOLD = 10  # frames at its own size: three more than there, to read EARLY or LATE
WORD_EXIT = (  # width, height
    (1.0, 0.87), (1.0, 0.74), (1.0, 0.57), (1.0, 0.43), (1.0, 0.19), (0.88, 0.19), (0.75, 0.19),
    (0.63, 0.19), (0.5, 0.19), (0.38, 0.19), (0.25, 0.19), (0.1, 0.14), (0.04, 0.14),
)  # fmt: skip
WORD_OUT = len(WORD_POP) + WORD_HOLD  # the frame it starts to leave on
POPUP_S = (WORD_OUT + len(WORD_EXIT)) / 60  # in-lane judgement text, start to end
# How much of that landing each word gets: a miss only appears.
POP_SHARE = {Judgement.PERFECT: 1.0, Judgement.GOOD: 0.5, Judgement.MISS: 0.0}

# How wide each lane is against the others: crashes, snare and kick get more.
LANE_WEIGHTS = {
    "crash_l": 1.3, "hihat": 1.0, "hh_pedal": 1.0, "snare": 1.12, "tom_hi": 1.0, "kick": 1.3,
    "tom_mid": 1.0, "tom_floor": 1.0, "crash_r": 1.25, "ride": 0.95,
}  # fmt: skip
CYMBALS = frozenset({"crash_l", "hihat", "crash_r", "ride"})
# How far below the line each pad's middle sits: staggered, like a real kit.
PAD_DROP = {
    "crash_l": 42, "hihat": 48, "hh_pedal": 74, "snare": 62, "tom_hi": 42, "kick": 74,
    "tom_mid": 42, "tom_floor": 62, "crash_r": 44, "ride": 44,
}  # fmt: skip
ICONS = {
    "crash_l": "cymbal", "hihat": "hihat", "hh_pedal": "pedal", "snare": "drum",
    "tom_hi": "drum", "kick": "kick", "tom_mid": "drum", "tom_floor": "drum",
    "crash_r": "cymbal", "ride": "cymbal",
}  # fmt: skip
JUDGE_FILLS = {
    Judgement.PERFECT: ui.GOLD_FILL,
    Judgement.GOOD: ui.fill_from(JUDGE_COLORS[Judgement.GOOD]),
    Judgement.MISS: ui.fill_from(JUDGE_COLORS[Judgement.MISS]),
}
NEON: ui.Color = (60, 214, 255)  # the frame round the lanes

# The streaks of a burst: angle, length and half-width against its radius. One
# long slanted one, its shorter other half, and a scatter of thin ones.
RAYS = (
    (3.45, 1.0, 0.05), (0.31, 0.72, 0.045), (0.0, 0.62, 0.02), (math.pi, 0.6, 0.02),
    (0.95, 0.5, 0.02), (1.5, 0.62, 0.022), (2.05, 0.48, 0.02), (2.65, 0.56, 0.02),
    (4.0, 0.6, 0.022), (4.4, 0.46, 0.02), (4.78, 0.68, 0.024), (5.25, 0.5, 0.02),
    (5.75, 0.64, 0.022),
)  # fmt: skip

Hit = tuple[Judgement, float, "float | None"]  # judgement, wall time, delta


# -- shapes ---------------------------------------------------------------------


def foot_svg(
    cx: float, cy: float, h: float, color: art.Color, left: bool = False, turn: float = 0.0
) -> str:
    """A bare footprint `h` tall, centred on (cx, cy), toes up, turned clockwise
    by `turn` radians."""
    m = -1 if left else 1  # the big toe is on the inside
    c = art.hexc(color)
    x, y, u = cx, cy - h / 2, h / 100
    sole = (
        f"M {x - m * 20 * u:.2f} {y + 40 * u:.2f} "
        f"C {x - m * 20 * u:.2f} {y + 20 * u:.2f} {x + m * 22 * u:.2f} {y + 20 * u:.2f} "
        f"{x + m * 22 * u:.2f} {y + 44 * u:.2f} "
        f"C {x + m * 22 * u:.2f} {y + 62 * u:.2f} {x + m * 12 * u:.2f} {y + 66 * u:.2f} "
        f"{x + m * 13 * u:.2f} {y + 84 * u:.2f} "
        f"C {x + m * 13 * u:.2f} {y + 104 * u:.2f} {x - m * 13 * u:.2f} {y + 104 * u:.2f} "
        f"{x - m * 12 * u:.2f} {y + 84 * u:.2f} "
        f"C {x - m * 11 * u:.2f} {y + 66 * u:.2f} {x - m * 20 * u:.2f} {y + 58 * u:.2f} "
        f"{x - m * 20 * u:.2f} {y + 40 * u:.2f} Z"
    )
    toes = ((-15, 13, 9), (-1, 8, 6.4), (10, 11, 5.4), (19, 17, 4.8), (25, 25, 4.2))
    out = f'<path d="{sole}" fill="{c}"/>'
    for dx, dy, r in toes:
        out += (
            f'<circle cx="{x + m * dx * u:.2f}" cy="{y + dy * u:.2f}" r="{r * u:.2f}" fill="{c}"/>'
        )
    if turn:
        out = f'<g transform="rotate({math.degrees(turn):.2f} {cx:.2f} {cy:.2f})">{out}</g>'
    return out


def wedge_points(cx: float, cy: float, w: float, h: float, lean: float) -> list[art.Point]:
    """A slice of cymbal, bell at the top, rim at the bottom, swung by `lean`
    radians: the shape of an electronic cymbal pad."""
    out: list[art.Point] = []
    r = h
    top = cy - h * 0.56
    half = math.atan2(w / 2, h * 0.8)
    for i in range(9):
        a = math.pi / 2 + lean + half * (1 - i / 4)
        out.append((cx - lean * h * 0.5 + r * math.cos(a), top + r * math.sin(a)))
    for side in (-1, 1):
        a = math.pi / 2 + lean + half * 0.8 * side
        out.append((cx - lean * h * 0.5 + r * 0.2 * math.cos(a), top + r * 0.2 * math.sin(a)))
    # centred by its outline, so it sits square on a bar however far it swings
    xs, ys = [p[0] for p in out], [p[1] for p in out]
    dx, dy = cx - (min(xs) + max(xs)) / 2, cy - (min(ys) + max(ys)) / 2
    return [(x + dx, y + dy) for x, y in out]


def neon(points: list[art.Point], fill: str, color: art.Color, lw: float, glow: float) -> str:
    """A filled shape with a bright rim and a soft glow of the same colour."""
    out = ""
    for k, op in ((5.0, 0.12), (3.2, 0.22), (2.0, 0.4)):
        out += art.poly(points, "none", art.hexc(color), lw * k, op * glow, "round")
    return out + art.poly(points, fill, art.hexc(color), lw, 1.0, "round")


def oval(cx: float, cy: float, rx: float, ry: float) -> list[art.Point]:
    return [(cx + rx * math.cos(math.tau * i / 40), cy + ry * math.sin(math.tau * i / 40))
            for i in range(40)]  # fmt: skip


def tipped(points: list[art.Point], cx: float, cy: float, swing: float) -> list[art.Point]:
    """A cymbal tipping toward you (`swing` 1: tall and narrow) or away (-1: flat
    and wide), about its middle."""
    sx, sy = 1 - 0.1 * swing, 1 + 0.32 * swing
    return [(cx + (x - cx) * sx, cy + (y - cy) * sy) for x, y in points]


def beat_phase(grid: Sequence[tuple[float, bool]], now: float) -> float:
    """How far through its beat song time `now` is, 0 to 1. Before the first
    beat line and after the last, the nearest beat's length carries on."""
    if len(grid) < 2:
        return 0.0
    i = min(max(bisect_right(grid, (now, True)) - 1, 0), len(grid) - 2)
    start, length = grid[i][0], grid[i + 1][0] - grid[i][0]
    return (now - start) / length % 1.0 if length > 0 else 0.0


def pad_svg(lane: str, w: int, h: int, lit: bool, scale: float) -> str:
    """One drum of the kit under the line: black rubber with a glowing rim."""
    c = LANE_COLORS[lane]
    lw = max(1.4, 2.6 * scale)
    cx, cy = w / 2, h / 2
    rim = art.shade(c, 0.55) if lit else c
    glow = 1.6 if lit else 0.9
    top, low = (art.shade(c, 0.25), c) if lit else ((52, 54, 70), (16, 16, 26))
    defs = art.linear("f", 0, h * 0.15, 0, h * 0.85, [(0, top, 1), (1, low, 1)])
    if lane in PEDAL_LANES:
        tw, bw, ph = w * 0.36, w * 0.6, h * 0.72
        lean = w * 0.14 if lane == "hh_pedal" else 0.0
        y0, y1 = cy - ph / 2, cy + ph / 2
        plate: list[art.Point] = [
            (cx - tw / 2 - lean, y0),
            (cx + tw / 2 - lean, y0),
            (cx + bw / 2 + lean, y1),
            (cx - bw / 2 + lean, y1),
        ]
        metal = (art.shade(c, 0.4), c) if lit else ((214, 218, 232), (92, 96, 120))
        defs = art.linear("f", 0, y0, 0, y1, [(0, metal[0], 1), (1, metal[1], 1)])
        body = neon(plate, "url(#f)", rim, lw, glow)
        for i in range(1, 5):
            k = i / 5.5
            half = (tw + (bw - tw) * k) / 2 * 0.66
            x, y = cx - lean + 2 * lean * k, y0 + ph * k
            body += (
                f'<line x1="{x - half:.1f}" y1="{y:.1f}" x2="{x + half:.1f}" y2="{y:.1f}" '
                f'stroke="#26283c" stroke-width="{lw * 1.1:.2f}"/>'
            )
        return art.doc(w, h, body, defs)
    if lane in CYMBALS:
        lean = 0.34 if lane in ("crash_l", "hihat") else -0.34
        points = wedge_points(cx, cy, w * 0.78, h * 0.74, lean)
        body = neon(points, "url(#f)", rim, lw, glow)
        bx = (points[-1][0] + points[-2][0]) / 2  # the bell sits on the narrow end
        by = (points[-1][1] + points[-2][1]) / 2
        body += neon(oval(bx, by, w * 0.14, h * 0.11), "#0a0a14", rim, lw, glow * 0.6)
        return art.doc(w, h, body, defs)
    rx, ry, deep = w * 0.41, h * 0.27, h * 0.09
    body = neon(oval(cx, cy + deep, rx, ry), "#08080f", rim, lw * 1.5, glow)
    body += art.poly(oval(cx, cy, rx * 0.94, ry * 0.94), "url(#f)", "#000000", lw * 0.6)
    body += art.poly(oval(cx, cy, rx * 0.8, ry * 0.78), "none", "#ffffff", lw * 0.35, 0.25)
    return art.doc(w, h, body, defs)


def hand_badge(text: ui.Text, hand: str, d: int) -> pygame.Surface:
    """The disc that says which hand plays a note, `d` across: R dark on white, L
    white on black. With no hand named, an empty grey ring."""
    paper, ink = (art.WHITE, ui.INK) if hand == "R" else (ui.INK, art.WHITE)
    if not hand:
        ink = ui.TEXT_FAINT
    lw = max(1.0, d * 0.08)
    body = (
        f'<circle cx="{d / 2}" cy="{d / 2}" r="{(d - lw) / 2:.2f}" '
        f'fill="{art.hexc(paper)}" stroke="{art.hexc(ink)}" stroke-width="{lw:.2f}"/>'
    )
    surf = svg.render(art.doc(d, d, body), (d, d)).copy()
    if hand:
        letter = text.render(hand, round(d * 0.8 / text.scale), ink)
        # Centred by its ink: a font leaves more room above a capital than below it.
        glyph = letter.subsurface(letter.get_bounding_rect())
        surf.blit(glyph, glyph.get_rect(center=surf.get_rect().center))
    return surf


def word_scale(judgement: Judgement, frame: int) -> tuple[float, float]:
    """How wide and how tall a judgement word is on a frame of its life, against
    its own size."""
    if frame < len(WORD_POP):
        size = 1 + (WORD_POP[frame] - 1) * POP_SHARE[judgement]
        return size, size
    return (1.0, 1.0) if frame < WORD_OUT else WORD_EXIT[frame - WORD_OUT]


def flare_svg(d: int, k: float) -> str:
    """The burst of light on a hit, `k` (0 to 1) of the way through: a lens flare
    in white on black, to be tinted."""
    c = r = d / 2
    power = (1 - k) ** 1.6
    glow_r = r * 0.72 * (1 - 0.6 * k)
    defs = art.radial("g", c, c, glow_r, [
        (0, art.WHITE, power), (0.35, art.WHITE, power * 0.5), (1, art.WHITE, 0)])  # fmt: skip
    body = f'<rect width="{d}" height="{d}" fill="#000000"/>'
    body += f'<circle cx="{c}" cy="{c}" r="{glow_r:.2f}" fill="url(#g)"/>'
    for i, (angle, length, width) in enumerate(RAYS):
        far, wide = r * length * (1 - 0.45 * k), max(0.5, r * width)
        defs += art.radial(f"r{i}", c, c, far, [
            (0, art.WHITE, power), (0.5, art.WHITE, power * 0.6), (1, art.WHITE, 0)])  # fmt: skip
        dx, dy = math.cos(angle), math.sin(angle)
        tip = (c + far * dx, c + far * dy)
        body += art.poly(
            [(c - wide * dy, c + wide * dx), tip, (c + wide * dy, c - wide * dx)], f"url(#r{i})"
        )
    ring = r * (0.42 + 0.2 * (1 - (1 - k) ** 2))  # it outlives the light
    body += (
        f'<circle cx="{c}" cy="{c}" r="{ring:.2f}" fill="none" stroke="#ffffff" '
        f'stroke-width="{max(1.0, r * 0.018):.2f}" opacity="{0.6 * (1 - k) ** 0.8:.3f}"/>'
    )
    return art.doc(d, d, body, defs)


def core_svg(d: int, k: float) -> str:
    """The white-hot middle of that burst, which keeps no colour."""
    c, power = d / 2, (1 - k) ** 1.6
    defs = art.radial("g", c, c, c * (1 - 0.6 * k), [
        (0, art.WHITE, power), (0.3, art.WHITE, power * 0.8), (1, art.WHITE, 0)])  # fmt: skip
    body = f'<rect width="{d}" height="{d}" fill="#000000"/>'
    return art.doc(d, d, body + f'<circle cx="{c}" cy="{c}" r="{c}" fill="url(#g)"/>', defs)


class Highway:
    def __init__(
        self,
        rect: pygame.Rect,
        layout: Layout,
        notes: Sequence[TimedNote],
        scroll_seconds: float,
        text: ui.Text,
        key_labels: dict[str, str] | None = None,
        reduce_motion: bool = False,
        strip_h: int = 0,
    ) -> None:
        """`strip_h` is more room below the pads, in screen pixels, for the
        sticking strip."""
        self.rect = rect
        self.layout = layout
        self.notes = notes  # sorted by time, same order as Judge.notes
        self.text = text
        self.reduce_motion = reduce_motion
        self.scroll_seconds = scroll_seconds
        px = text.px
        self._times = [n.time for n in notes]
        self.footer_h = px(FOOTER_H) + strip_h
        self.hit_y = rect.bottom - self.footer_h
        self.pps = (self.hit_y - rect.top) / scroll_seconds  # pixels per second
        self.rail_w = px(RAIL_W)
        self.road = rect.inflate(-2 * self.rail_w, 0)  # the lanes, without the frame
        # Lane edges, shared out by weight and rounded so neighbours always touch.
        weights = [LANE_WEIGHTS[lane] for lane in layout.lanes]
        total, run = sum(weights), 0.0
        edges = [self.road.left]
        for weight in weights:
            run += weight
            edges.append(self.road.left + round(self.road.width * run / total))
        self._span = {
            lane: (edges[i], max(1, edges[i + 1] - edges[i])) for i, lane in enumerate(layout.lanes)
        }
        self.hits: dict[str, Hit] = {}
        self.autos: dict[str, float] = {}  # lane -> when the game last played it
        self._combo = 0
        self._hop: float | None = None  # when the latest wave started
        self._key_labels = key_labels or {}
        # Largest judgement word that stays within about a lane and a half.
        room = self.road.width / len(layout.lanes) * 1.5
        self._popup_size = next(
            (s for s in range(36, ui.CAPTION, -1) if text.width("PERFECT", s, True) <= room),
            ui.CAPTION,
        )
        # Each note from one end of its swing to the other: on the beat, then between.
        # With motion reduced there is only the pose in the middle.
        swings = [0.0] if reduce_motion else [
            math.cos(math.pi * i / (POSES - 1)) for i in range(POSES)]  # fmt: skip
        self._note_sprites: dict[tuple[str, bool], list[pygame.Surface]] = {}
        for lane in layout.lanes:
            icons = [self._make_icon(lane, swing) for swing in swings]
            for ghost in (False, True):
                self._note_sprites[lane, ghost] = self._make_notes(lane, ghost, icons, swings)
        self._hands = {
            hand: hand_badge(text, hand, max(MIN_HAND_D, px(HAND_D)))
            for hand in sorted({n.hand for n in notes if n.hand})
        }
        self._background = self._make_background()
        self._glass: pygame.Surface | None = None  # the same, letting a video through
        self.see_through = False
        self._lit = {lane: self._make_pad(lane, lit=True) for lane in layout.lanes}
        self._beams = {lane: self._make_beam(lane) for lane in layout.lanes}
        self._hit_glow = self._make_hit_glow()
        self._flares = [] if reduce_motion else self._make_flares()
        self._sparks: dict[tuple[str, int], pygame.Surface] = {}
        self._popups: dict[tuple[Judgement | None, tuple[float, float]], pygame.Surface] = {}

    # -- geometry ------------------------------------------------------------

    def y_at(self, note_time: float, now: float) -> float:
        """Where a note is: its middle is on `hit_y` exactly at its time."""
        return self.hit_y - (note_time - now) * self.pps

    def lane_rect(self, lane: str) -> pygame.Rect:
        """The column a lane fills, from the top down to the hit line."""
        left, width = self._span[lane]
        return pygame.Rect(left, self.rect.top, width, self.hit_y - self.rect.top)

    def lane_x(self, lane: str) -> int:
        """The middle of a lane. The same at every height: lanes run straight down."""
        left, width = self._span[lane]
        return left + width // 2

    def hand_x(self, lane: str, hand: str) -> int:
        """Where a hand's mark sits across a lane: right of the middle for R, left for L."""
        side = round(self._span[lane][1] * HAND_SIDE)
        return self.lane_x(lane) + (side if hand == "R" else -side)

    def pad_center(self, lane: str) -> tuple[int, int]:
        """Where a lane's pad sits: under it, kept clear of the frame."""
        half = self._pad_size()[0] * 2 // 5
        x = max(self.road.left + half, min(self.road.right - half, self.lane_x(lane)))
        return x, self.hit_y + self.text.px(PAD_DROP[lane])

    # -- pre-rendered pieces -------------------------------------------------

    def _make_icon(self, lane: str, swing: float) -> pygame.Surface | None:
        """The cymbal or footprint that rides a lane's notes, at `swing` (1 to -1)
        of its rocking. Its centre is the bar's; drums have none."""
        px = self.text.px
        w = max(6, self._span[lane][1] - px(3))
        c, lw = LANE_COLORS[lane], max(1.0, 1.9 * self.text.scale)
        if lane in PEDAL_LANES:
            left = lane == "hh_pedal"
            foot_h = min(px(50), round(w * 1.05))
            turn = FOOT_SWING * (-swing if left else swing)
            size = (w, foot_h + 2)
            cx, cy = size[0] / 2, size[1] / 2
            body = foot_svg(cx, cy, foot_h, art.shade(c, -0.62), left, turn)
            body += foot_svg(cx, cy, foot_h * 0.88, art.shade(c, 0.6), left, turn)
        elif lane in CYMBALS:
            side = 1 if lane in ("crash_l", "hihat") else -1
            wide = min(px(50), round(w * 0.84))
            size = (w, round(wide * 1.16) + 2)
            cx, cy = size[0] / 2, size[1] / 2
            points = wedge_points(cx, cy, wide, wide * 0.8, side * (0.3 + 0.12 * swing))
            points = tipped(points, cx, cy, swing)
            rim = art.shade(c, 0.35)
            body = art.poly(points, art.hexc(art.shade(c, -0.5)), art.hexc(rim), lw, join="round")
            bx = (points[-1][0] + points[-2][0]) / 2  # the bell, on the narrow end
            by = (points[-1][1] + points[-2][1]) / 2
            bell = tipped(oval(bx, by, wide * 0.16, wide * 0.11), bx, by, swing)
            body += art.poly(bell, art.hexc(art.shade(c, -0.1)), art.hexc(rim), lw * 0.8)
        else:
            return None
        return svg.render(art.doc(*size, body), size)

    def _make_notes(
        self,
        lane: str,
        ghost: bool,
        icons: Sequence[pygame.Surface | None],
        swings: Sequence[float],
    ) -> list[pygame.Surface]:
        """A bright bar across the lane, white-hot in the middle, in front of each
        of `icons`. The middle of every picture is the note's position."""
        px, s = self.text.px, self.text.scale
        w = max(6, self._span[lane][1] - px(3))
        bar_h = max(4, px(NOTE_H * (0.75 if ghost else 1)))
        h = bar_h + 2
        c = LANE_COLORS[lane]
        cx, cy, lw = w / 2, h / 2, max(1.0, 1.6 * s)
        bw = w * (0.62 if ghost else 1.0)
        x0, y0 = cx - bw / 2, cy - bar_h / 2
        defs = art.linear("n", 0, y0, 0, y0 + bar_h, [
            (0, art.shade(c, 0.35), 1), (0.5, c, 1), (1, art.shade(c, -0.3), 1)])  # fmt: skip
        defs += art.linear("h", x0, 0, x0 + bw, 0, [
            (0, art.WHITE, 0.1), (0.5, art.WHITE, 0.95), (1, art.WHITE, 0.1)])  # fmt: skip
        body = (
            f'<rect x="{x0:.2f}" y="{y0:.2f}" width="{bw:.2f}" height="{bar_h}" fill="url(#n)"/>'
            f'<rect x="{x0 + lw:.2f}" y="{y0 + bar_h * 0.28:.2f}" width="{bw - 2 * lw:.2f}" '
            f'height="{bar_h * 0.36:.2f}" fill="url(#h)"/>'
        )
        bar = svg.render(art.doc(w, h, body, defs), (w, h))
        out = []
        for icon, swing in zip(icons, swings, strict=True):
            lit = bar.copy()
            glow = round(PULSE * (1 + swing) / 2) if len(swings) > 1 else 0
            lit.fill((glow, glow, glow), special_flags=pygame.BLEND_RGB_ADD)
            if icon is not None:
                # As odd or even in height as the bar, so both have the same middle row.
                tall = max(h, icon.get_height())
                note = pygame.Surface((w, tall + (tall - h) % 2), pygame.SRCALPHA)
                note.blit(icon, icon.get_rect(center=note.get_rect().center))
                note.blit(lit, (0, (note.get_height() - h) // 2))
                lit = note
            out.append(lit)
        return out

    def _road_svg(self) -> str:
        """The lanes: black tinted with their colour, a pattern per kind of
        drum, thin dividers and the glowing frame."""
        r, px, s = self.rect, self.text.px, self.text.scale
        hit, w, h = self.hit_y - r.top, r.width, r.height
        rw = self.rail_w
        body = f'<rect x="{rw}" y="0" width="{w - 2 * rw}" height="{h}" fill="#050510"/>'
        for lane in self.layout.lanes:
            x, lw = self._span[lane][0] - r.left, self._span[lane][1]
            c = LANE_COLORS[lane]
            body += (
                f'<rect x="{x}" y="0" width="{lw}" height="{hit}" '
                f'fill="{art.hexc(art.mix(ui.LANE_BASE, c, ui.LANE_TINT))}"/>'
            )
            motif = art.mix(ui.LANE_BASE, c, ui.LANE_TINT + 0.09)
            step = px(92)
            if lane in PEDAL_LANES:
                for i in range(hit // step + 1):
                    body += foot_svg(x + lw / 2, step * (i + 0.5), min(step * 0.8, lw * 1.25),
                                     motif, lane == "hh_pedal")  # fmt: skip
            elif lane in CYMBALS:
                for i in range(hit // step + 1):
                    y, d = step * (i + 0.2), lw * 0.42
                    body += art.poly(
                        [
                            (x, y),
                            (x + lw / 2, y + d),
                            (x + lw, y),
                            (x + lw, y + d),
                            (x + lw / 2, y + 2 * d),
                            (x, y + d),
                        ],
                        art.hexc(motif),
                    )
        # the floor the kit stands on: also cuts the patterns off at the line
        body += f'<rect x="{rw}" y="{hit}" width="{w - 2 * rw}" height="{h - hit}" fill="#0a0a1a"/>'
        for lane in self.layout.lanes[1:]:
            x = self._span[lane][0] - r.left
            body += (
                f'<line x1="{x}" y1="0" x2="{x}" y2="{hit}" stroke="{art.hexc(ui.SEPARATOR)}" '
                f'stroke-width="{max(1.0, 1.6 * s):.2f}"/>'
            )
        for cx in (rw / 2, w - rw / 2):  # the neon frame
            for width, op in ((rw * 1.0, 0.45), (rw * 0.62, 0.8)):
                body += (
                    f'<line x1="{cx}" y1="0" x2="{cx}" y2="{h}" stroke="{art.hexc(NEON)}" '
                    f'stroke-width="{width:.2f}" opacity="{op}"/>'
                )
            body += (
                f'<line x1="{cx}" y1="0" x2="{cx}" y2="{h}" stroke="#ffffff" '
                f'stroke-width="{max(1.0, rw * 0.25):.2f}"/>'
            )
        return art.doc(w, h, body)

    def _pad_size(self) -> tuple[int, int]:
        average = self.road.width / len(self.layout.lanes)
        w = max(12, min(self.text.px(108), round(average * 1.55)))
        return w, max(10, round(w * 0.86))

    def _make_pad(self, lane: str, lit: bool) -> pygame.Surface:
        w, h = self._pad_size()
        return svg.render(pad_svg(lane, w, h, lit, self.text.scale), (w, h))

    def _make_background(self) -> pygame.Surface:
        """The lanes, each key's name just above the line, and the kit below it."""
        r, px, text = self.rect, self.text.px, self.text
        surf = svg.render(self._road_svg(), r.size).copy()
        # The pedals first: the drums stand in front of them.
        for lane in sorted(self.layout.lanes, key=lambda name: name not in PEDAL_LANES):
            pad = self._make_pad(lane, lit=False)
            x, y = self.pad_center(lane)
            surf.blit(pad, pad.get_rect(center=(x - r.left, y - r.top)))
        for lane in self.layout.lanes:
            key = self._key_labels.get(lane)
            if key:
                room = self._span[lane][1] - px(4)
                text.draw(surf, text.fit(key, ui.CAPTION, room), ui.CAPTION,
                          (self.lane_x(lane) - r.left, self.hit_y - r.top - px(20)),
                          art.mix(LANE_COLORS[lane], art.WHITE, 0.6), "center", 175)  # fmt: skip
        return surf

    def _make_beam(self, lane: str) -> pygame.Surface:
        """A column of light standing on the hit line, filling the lane."""
        w, h = self._span[lane][1], max(2, (self.hit_y - self.rect.top) * 3 // 5)
        c = LANE_COLORS[lane]
        defs = art.linear("b", 0, 0, 0, h, [(0, c, 0), (0.6, c, 0.3),
                                            (1, art.shade(c, 0.45), 0.85)])  # fmt: skip
        body = f'<rect x="0" y="0" width="{w}" height="{h}" fill="url(#b)"/>'
        return svg.render(art.doc(w, h, body, defs), (w, h)).copy()

    def _make_hit_glow(self) -> pygame.Surface:
        w, h = self.road.width, self.text.px(30)
        defs = art.linear("g", 0, 0, 0, h, [(0, ui.HIT_LINE, 0), (0.5, ui.HIT_LINE, 0.5),
                                            (1, ui.HIT_LINE, 0)])  # fmt: skip
        body = f'<rect x="0" y="0" width="{w}" height="{h}" fill="url(#g)"/>'
        return svg.render(art.doc(w, h, body, defs), (w, h))

    def _make_flares(self) -> list[tuple[pygame.Surface, pygame.Surface]]:
        """Every frame of the burst before it takes a colour: its light and its core."""
        d = max(16, self.text.px(SPARK_R * 2))
        inner = max(4, d // 4)
        steps = [i / SPARK_FRAMES for i in range(SPARK_FRAMES)]
        return [
            (
                svg.render(flare_svg(d, k), (d, d)),
                svg.render(core_svg(inner, k), (inner, inner)),
            )
            for k in steps
        ]

    def _spark(self, lane: str, frame: int) -> pygame.Surface:
        """Frame `frame` of the burst in a lane's colour, on black: it is added to
        the picture, so it lights what it covers and never hides a note."""
        key = (lane, frame)
        surf = self._sparks.get(key)
        if surf is None:
            light, core = self._flares[frame]
            surf = light.copy()
            surf.fill(LANE_COLORS[lane], special_flags=pygame.BLEND_RGB_MULT)
            middle = core.get_rect(center=surf.get_rect().center)
            surf.blit(core, middle, special_flags=pygame.BLEND_RGB_ADD)
            self._sparks[key] = surf
        return surf

    def _popup(
        self, judgement: Judgement | None, scale: tuple[float, float] = (1.0, 1.0)
    ) -> pygame.Surface:
        """The judgement word, with a slash of light through it for a PERFECT, at
        `scale` of its own width and height. None is AUTO: the game played it."""
        surf = self._popups.get((judgement, scale))
        if surf is None and scale != (1.0, 1.0):
            word_art = self._popup(judgement)
            w, h = (max(1, round(n * k)) for n, k in zip(word_art.get_size(), scale, strict=True))
            surf = self._popups[judgement, scale] = pygame.transform.smoothscale(word_art, (w, h))
        elif surf is None:
            px, size = self.text.px, self._popup_size
            word = "AUTO" if judgement is None else judgement.value.capitalize()
            tw = self.text.width(word, size, True)
            box = pygame.Rect(0, 0, tw + px(36), px(size * 1.7))
            surf = pygame.Surface(box.size, pygame.SRCALPHA)
            if judgement is Judgement.PERFECT:
                b, t = box.h * 0.86, box.h * 0.14
                slash = [
                    (0, b),
                    (box.w * 0.5, box.h * 0.44),
                    (box.w, t),
                    (box.w * 0.5, box.h * 0.6),
                ]
                surf.blit(svg.render(art.doc(*box.size, art.poly(slash, "#ffe600", opacity=0.75)),
                                     box.size), (0, 0))  # fmt: skip
            fill = ui.CHROME_FILL if judgement is None else JUDGE_FILLS[judgement]
            ui.fancy(self.text, surf, word, size, box.center, fill, "center",
                     outline=(12, 8, 24))  # fmt: skip
            self._popups[judgement, scale] = surf
        return surf

    # -- state ---------------------------------------------------------------

    def register(
        self, lane: str, judgement: Judgement, wall_time: float, delta_s: float | None = None
    ) -> None:
        """Record a hit or miss so the lane can react to it."""
        self.hits.pop(lane, None)  # to the end: the newest word is drawn over its neighbours
        self.hits[lane] = (judgement, wall_time, delta_s)

    def register_auto(self, lane: str, wall_time: float) -> None:
        """The game played this lane: its pad lights and it says AUTO, not a verdict."""
        self.register(lane, Judgement.STRAY, wall_time)
        self.autos.pop(lane, None)
        self.autos[lane] = wall_time

    # -- drawing -------------------------------------------------------------

    def _hop_height(self, wall_time: float, slot: int) -> float:
        """How far above its resting place the `slot`th part of the combo is,
        counting digits from the left and then the word. Before scaling."""
        if self._hop is None:
            return 0.0
        step = (wall_time - self._hop - slot * HOP_STAGGER_S) * 60
        i = math.floor(step)
        if not 0 <= i < len(HOP_CURVE) - 1:
            return 0.0
        low, high = HOP_CURVE[i], HOP_CURVE[i + 1]
        return HOP_H * (low + (high - low) * (step - i))

    def draw(
        self,
        surface: pygame.Surface,
        now: float,
        wall_time: float,
        results: Sequence[Judgement | None],
        grid: Sequence[tuple[float, bool]],
        combo: int = 0,
        behind: Callable[[], None] | None = None,
    ) -> None:
        """`grid` is (time, is_bar_line) per beat, sorted by time. `behind` draws
        something on the lanes that the notes pass over."""
        r, px, road = self.rect, self.text.px, self.road
        if combo > self._combo and not self.reduce_motion:
            self._hop = wall_time
        self._combo = combo
        prev_clip = surface.get_clip()
        surface.set_clip(r)
        background = self._background
        if self.see_through:
            if self._glass is None:
                self._glass = background.copy()
                self._glass.fill((255, 255, 255, GLASS), special_flags=pygame.BLEND_RGBA_MULT)
            background = self._glass
        surface.blit(background, r.topleft)

        # Only what is inside the visible time window gets drawn.
        margin = px(30) / self.pps
        t_top = now + (self.hit_y - r.top) / self.pps + margin
        t_bottom = now - margin

        # Nothing that belongs above the line is drawn over the pads.
        surface.set_clip(pygame.Rect(road.left, r.top, road.width, self.hit_y - r.top))
        for t, is_bar in grid:
            if t < t_bottom:
                continue
            if t > t_top:
                break
            y = round(self.y_at(t, now))
            pygame.draw.line(surface, ui.BAR_LINE if is_bar else ui.BEAT_LINE, (road.left, y),
                             (road.right, y), max(1, px(2 if is_bar else 1)))  # fmt: skip

        if behind is not None:
            behind()
        elif combo >= 4:  # behind the notes, so it never hides one
            y = r.top + round((self.hit_y - r.top) * COMBO_Y)
            digits = str(combo)
            hops = [round(px(self._hop_height(wall_time, i))) for i in range(len(digits) + 1)]
            box = ui.fancy(
                self.text,
                surface,
                digits,
                COMBO_SIZE,
                (road.centerx, y),
                ui.CHROME_FILL,
                "center",
                outline=(24, 40, 226),
                tabular=True,
                lifts=hops[:-1],
            )
            label_top = box.bottom - px(26) - hops[-1]
            ui.fancy(self.text, surface, "COMBO", ui.TITLE, (road.centerx, label_top),
                     anchor="midtop")  # fmt: skip

        if not self.reduce_motion:
            for lane, (judgement, t_hit, _) in self.hits.items():
                age = wall_time - t_hit
                if judgement is not Judgement.MISS and 0 <= age < FLASH_S:
                    beam = self._beams[lane]
                    beam.set_alpha(round(255 * (1 - ui.ease_out(age / FLASH_S))))
                    surface.blit(beam, beam.get_rect(bottomleft=(self._span[lane][0], self.hit_y)))
        surface.set_clip(r)

        glow = self._hit_glow
        surface.blit(glow, glow.get_rect(center=(road.centerx, self.hit_y)))
        thick = max(2, px(5))
        pygame.draw.rect(
            surface, ui.HIT_LINE, (road.left, self.hit_y - thick // 2, road.width, thick)
        )

        lo = bisect_left(self._times, t_bottom)
        hi = bisect_right(self._times, t_top)
        # there and back once a beat; a still highway has only the one pose
        away = 1 - abs(1 - 2 * beat_phase(grid, now))
        for i in range(hi - 1, lo - 1, -1):  # later notes first, so nearer ones sit on top
            res = results[i]
            if res is Judgement.PERFECT or res is Judgement.GOOD:
                continue
            note = self.notes[i]
            poses = self._note_sprites[note.lane, note.ghost]
            sprite = poses[round(away * (len(poses) - 1))]
            sprite.set_alpha(55 if res is Judgement.MISS else (165 if note.ghost else 255))
            center = (self.lane_x(note.lane), round(self.y_at(note.time, now)))
            surface.blit(sprite, sprite.get_rect(center=center))
            if note.hand:  # as clear on a ghost note as on any other
                mark = self._hands[note.hand]
                mark.set_alpha(55 if res is Judgement.MISS else 255)
                at = (self.hand_x(note.lane, note.hand), center[1])
                surface.blit(mark, mark.get_rect(center=at))

        self._draw_targets(surface, wall_time)
        self._draw_popups(surface, wall_time)
        surface.set_clip(prev_clip)

    def _draw_targets(self, surface: pygame.Surface, wall_time: float) -> None:
        """A struck pad lights up (and the line bursts, unless motion is reduced)."""
        for lane, hit in self.hits.items():
            if hit[0] is Judgement.MISS:
                continue
            age = wall_time - hit[1]
            if 0 <= age < FLASH_S:
                lit = self._lit[lane]
                lit.set_alpha(round(255 * (1 - (age / FLASH_S) ** 3)))  # held, then gone
                surface.blit(lit, lit.get_rect(center=self.pad_center(lane)))
            if not self.reduce_motion and 0 <= age < SPARK_S and hit[0] is not Judgement.STRAY:
                frame = min(SPARK_FRAMES - 1, int(age / SPARK_S * SPARK_FRAMES))
                spark = self._spark(lane, frame)
                box = spark.get_rect(center=(self.lane_x(lane), self.hit_y))
                surface.blit(spark, box, special_flags=pygame.BLEND_RGB_ADD)

    def _draw_popups(self, surface: pygame.Surface, wall_time: float) -> None:
        """Judgement text in the lane it belongs to: it pops, holds and collapses,
        or with motion reduced only fades."""
        px = self.text.px
        words: list[tuple[str, Judgement | None, float, float | None]] = [
            (lane, judgement, t, delta)
            for lane, (judgement, t, delta) in self.hits.items()
            if judgement is not Judgement.STRAY and lane not in self.autos
        ]
        # your own stray on a drum the game plays must not take its AUTO away
        words += [(lane, None, t, None) for lane, t in self.autos.items()]
        for lane, judgement, t_hit, delta in sorted(words, key=lambda w: w[2]):
            age = wall_time - t_hit
            if not 0 <= age < POPUP_S:
                continue
            word = self._popup(judgement)
            box = word.get_rect(center=(self.lane_x(lane), self.hit_y - px(78)))
            box.clamp_ip(self.road)  # the outer lanes' words stay on the road
            if self.reduce_motion:
                alpha = round(255 * (1 - (age / POPUP_S) ** 2))
                word.set_alpha(alpha)
                surface.blit(word, box)
            else:
                frame = min(int(age * 60), WORD_OUT + len(WORD_EXIT) - 1)
                scale = word_scale(judgement or Judgement.GOOD, frame)  # AUTO: half a pop
                alpha = 255 if frame < WORD_OUT else round(255 * scale[0] * scale[1])
                word = self._popup(judgement, scale)
                surface.blit(word, word.get_rect(center=box.center).clamp(self.road))
            if judgement is Judgement.GOOD and delta is not None:
                hint = "EARLY" if delta < 0 else "LATE"
                self.text.draw(surface, hint, ui.CAPTION, (box.centerx, box.bottom - px(4)),
                               ui.TEXT, "center", alpha, display=True)  # fmt: skip
