"""Lane and note rendering: a flat highway, as on the arcade machine. Notes are
thin bars that fall straight down their lane onto a yellow line; cymbals carry
a cymbal shape on the bar and pedals a footprint, so a lane reads without its
colour. Sizes are design pixels, scaled through Text.px.

`y_at` is the whole timing model: a note's middle reaches `hit_y` exactly at
the note's time, moving `pps` pixels a second.

Everything that does not move (lanes, their patterns, key names, the drum pads
under the line) is drawn once into one surface; a frame is that, the beat
lines, the notes and the hit effects.
"""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from collections.abc import Sequence

import pygame

from drumgame.chart.model import TimedNote
from drumgame.game import art, svg, ui
from drumgame.game.judge import Judgement
from drumgame.game.ui import JUDGE_COLORS, LANE_COLORS
from drumgame.lanes import PEDAL_LANES, Layout

FLASH_S = 0.16  # pad and beam after a hit
POPUP_S = 0.45  # in-lane judgement text
SPARK_S = 0.24  # the burst of light on a hit
FOOTER_H = 168  # below the hit line: the pads, then room for the gauge
PAD_H = 108  # how much of the footer the pads take
RAIL_W = 8  # the glowing frame down each side
COMBO_SIZE = 150
GLASS = 190  # how solid the lanes stay over a video, of 255
COMBO_Y = 0.2  # where the combo sits, as a share of the way down to the line
NOTE_H = 11
# The combo jumps the way it does in Drummania: each digit hops in turn, left to
# right, then the word. A new hit starts the wave again from the left.
HOP_H = 17  # how high each one goes
HOP_CURVE = (0.0, 0.6, 0.92, 1.0, 0.8, 0.3, 0.0)  # its height, every 60th of a second
HOP_STAGGER_S = 2 / 60  # how long after its left neighbour each one starts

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

Hit = tuple[Judgement, float, "float | None"]  # judgement, wall time, delta


# -- shapes ---------------------------------------------------------------------


def foot_svg(cx: float, cy: float, h: float, color: art.Color, left: bool = False) -> str:
    """A bare footprint `h` tall, centred on (cx, cy), toes up."""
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
    ) -> None:
        self.rect = rect
        self.layout = layout
        self.notes = notes  # sorted by time, same order as Judge.notes
        self.text = text
        self.reduce_motion = reduce_motion
        self.scroll_seconds = scroll_seconds
        px = text.px
        self._times = [n.time for n in notes]
        self.footer_h = px(FOOTER_H)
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
        self._combo = 0
        self._hop: float | None = None  # when the latest wave started
        self._key_labels = key_labels or {}
        # Largest judgement word that stays within about a lane and a half.
        room = self.road.width / len(layout.lanes) * 1.5
        self._popup_size = next(
            (s for s in range(36, ui.CAPTION, -1) if text.width("PERFECT", s, True) <= room),
            ui.CAPTION,
        )
        self._note_sprites = {
            (lane, ghost): self._make_note(lane, ghost)
            for lane in layout.lanes
            for ghost in (False, True)
        }
        self._background = self._make_background()
        self._glass: pygame.Surface | None = None  # the same, letting a video through
        self.see_through = False
        self._lit = {lane: self._make_pad(lane, lit=True) for lane in layout.lanes}
        self._beams = {lane: self._make_beam(lane) for lane in layout.lanes}
        self._hit_glow = self._make_hit_glow()
        self._sparks: dict[tuple[str, int], pygame.Surface] = {}
        self._popups: dict[Judgement, pygame.Surface] = {}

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

    def pad_center(self, lane: str) -> tuple[int, int]:
        """Where a lane's pad sits: under it, kept clear of the frame."""
        half = self._pad_size()[0] * 2 // 5
        x = max(self.road.left + half, min(self.road.right - half, self.lane_x(lane)))
        return x, self.hit_y + self.text.px(PAD_DROP[lane])

    # -- pre-rendered pieces -------------------------------------------------

    def _make_note(self, lane: str, ghost: bool) -> pygame.Surface:
        """A bright bar across the lane, white-hot in the middle, with the
        cymbal or footprint riding on it. Its centre is the note's position."""
        px, s = self.text.px, self.text.scale
        w = max(6, self._span[lane][1] - px(3))
        bar_h = max(4, px(NOTE_H * (0.75 if ghost else 1)))
        glyph_h = 0
        if lane in PEDAL_LANES:
            glyph_h = min(px(40), round(w * 0.95))
        elif lane in CYMBALS:
            glyph_h = min(px(30), round(w * 0.62))
        h = max(bar_h, glyph_h) + 2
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
        if lane in PEDAL_LANES:
            left = lane == "hh_pedal"
            body += foot_svg(cx, cy, glyph_h, art.shade(c, -0.62), left)
            body += foot_svg(cx, cy, glyph_h * 0.86, art.shade(c, 0.72), left)
        elif lane in CYMBALS:
            lean = 0.3 if lane in ("crash_l", "hihat") else -0.3
            points = wedge_points(cx, cy, glyph_h * 1.15, glyph_h * 0.86, lean)
            body += art.poly(
                points, "#0a0a18", art.hexc(art.shade(c, 0.45)), lw * 1.2, join="round"
            )
        return svg.render(art.doc(w, h, body, defs), (w, h))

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

    def _pad_svg(self, lane: str, w: int, h: int, lit: bool) -> str:
        """One drum of the kit under the line: black rubber with a glowing rim."""
        c = LANE_COLORS[lane]
        lw = max(1.4, 2.6 * self.text.scale)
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

    def _pad_size(self) -> tuple[int, int]:
        average = self.road.width / len(self.layout.lanes)
        w = max(12, min(self.text.px(108), round(average * 1.55)))
        return w, max(10, round(w * 0.86))

    def _make_pad(self, lane: str, lit: bool) -> pygame.Surface:
        w, h = self._pad_size()
        return svg.render(self._pad_svg(lane, w, h, lit), (w, h))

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

    def _spark(self, lane: str, frame: int) -> pygame.Surface:
        """Frame `frame` (0 to 5) of the burst on a hit: a star and a ring flying out."""
        key = (lane, frame)
        surf = self._sparks.get(key)
        if surf is None:
            d = max(8, round(self.text.px(130) * (0.6 + 0.08 * frame)))
            c = LANE_COLORS[lane]
            surf = pygame.Surface((d, d), pygame.SRCALPHA)
            surf.blit(art.glow_surface(d, c, 1.0), (0, 0))
            pygame.draw.circle(
                surf,
                (*art.shade(c, 0.6), 230),
                (d // 2, d // 2),
                round(d * (0.2 + 0.05 * frame)),
                max(1, self.text.px(3)),
            )
            star = art.icon_surface("sparkle", d * 4 // 5, d * 4 // 5, art.shade(c, 0.5))
            surf.blit(star, star.get_rect(center=(d // 2, d // 2)))
            surf.set_alpha(round(255 * (1 - frame / 6)))
            self._sparks[key] = surf
        return surf

    def _popup(self, judgement: Judgement) -> pygame.Surface:
        """The judgement word, with a slash of light through it for a PERFECT."""
        surf = self._popups.get(judgement)
        if surf is None:
            px, size = self.text.px, self._popup_size
            word = judgement.value.capitalize()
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
            ui.fancy(self.text, surf, word, size, box.center, JUDGE_FILLS[judgement], "center",
                     outline=(12, 8, 24))  # fmt: skip
            self._popups[judgement] = surf
        return surf

    # -- state ---------------------------------------------------------------

    def register(
        self, lane: str, judgement: Judgement, wall_time: float, delta_s: float | None = None
    ) -> None:
        """Record a hit or miss so the lane can react to it."""
        self.hits[lane] = (judgement, wall_time, delta_s)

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
    ) -> None:
        """`grid` is (time, is_bar_line) per beat, sorted by time."""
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

        if combo >= 4:  # behind the notes, so it never hides one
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
        for i in range(hi - 1, lo - 1, -1):  # later notes first, so nearer ones sit on top
            res = results[i]
            if res is Judgement.PERFECT or res is Judgement.GOOD:
                continue
            note = self.notes[i]
            sprite = self._note_sprites[(note.lane, note.ghost)]
            sprite.set_alpha(55 if res is Judgement.MISS else (165 if note.ghost else 255))
            center = (self.lane_x(note.lane), round(self.y_at(note.time, now)))
            surface.blit(sprite, sprite.get_rect(center=center))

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
                lit.set_alpha(round(255 * (1 - ui.ease_out(age / FLASH_S))))
                surface.blit(lit, lit.get_rect(center=self.pad_center(lane)))
            if not self.reduce_motion and 0 <= age < SPARK_S and hit[0] is not Judgement.STRAY:
                spark = self._spark(lane, min(5, int(age / SPARK_S * 6)))
                surface.blit(spark, spark.get_rect(center=(self.lane_x(lane), self.hit_y)))

    def _draw_popups(self, surface: pygame.Surface, wall_time: float) -> None:
        """Judgement text in the lane it belongs to, rising and fading."""
        px = self.text.px
        for lane, (judgement, t_hit, delta) in self.hits.items():
            age = wall_time - t_hit
            if judgement is Judgement.STRAY or not 0 <= age < POPUP_S:
                continue
            k = age / POPUP_S
            alpha = round(255 * (1 - k * k))
            y = self.hit_y - px(78) - (0 if self.reduce_motion else px(18) * ui.ease_out(k))
            popup = self._popup(judgement)
            popup.set_alpha(alpha)
            box = popup.get_rect(center=(self.lane_x(lane), round(y)))
            box.clamp_ip(self.road)  # the outer lanes' words stay on the road
            surface.blit(popup, box)
            if judgement is Judgement.GOOD and delta is not None:
                hint = "EARLY" if delta < 0 else "LATE"
                self.text.draw(surface, hint, ui.CAPTION, (box.centerx, box.bottom - px(4)),
                               ui.TEXT, "center", alpha, display=True)  # fmt: skip
