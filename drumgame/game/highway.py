"""Lane and note rendering: a perspective highway. Sizes are design pixels,
scaled through Text.px.

Timing is untouched by the perspective: `y_at` and `pps` still map a note's
time to a flat position that reaches `hit_y` exactly at the note's time. On
top of that, `Projection` turns the flat position into depth (0 at the hit
line, 1 at the far end, where notes appear) and depth into a screen position
and size, like a road seen from a driver's seat. Lanes converge toward a
vanishing point above the highway; notes grow as they come closer.

Everything that does not move (the road, rails, lane strings, pads, drum
icons, lane names and key caps) is drawn once into one surface; a frame is
that, the grid lines, the notes (pre-scaled sprites) and the hit effects.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Sequence
from dataclasses import dataclass

import pygame

from drumgame.chart.model import TimedNote
from drumgame.game import art, svg, ui
from drumgame.game.judge import Judgement
from drumgame.game.ui import JUDGE_COLORS, LANE_COLORS, LANE_LABELS
from drumgame.lanes import PEDAL_LANES, Layout

FLASH_S = 0.14  # pad target and beam after a hit
POPUP_S = 0.45  # in-lane judgement text
SPARK_S = 0.22  # the burst of light on a hit
FOOTER_H = 150  # below the hit line: drum icons, lane names, key caps
FAR_TOP = 150  # where the far end of the road sits, below the top of the highway
FAR_RATIO = 0.36  # how wide the far end is, as a share of the hit line's width
RAIL_W = 14  # steel rail width at the bottom edge
COMBO_SIZE = 112
NOTE_STEPS = 32  # pre-scaled sizes of each note sprite
FADE_FROM = 0.86  # depth where notes start fading in

ICONS = {
    "crash_l": "cymbal", "hihat": "hihat", "hh_pedal": "pedal", "snare": "drum",
    "tom_hi": "drum", "kick": "kick", "tom_mid": "drum", "tom_floor": "drum",
    "crash_r": "cymbal", "ride": "cymbal",
}  # fmt: skip
LANE_NAMES = {
    "crash_l": "L CRASH", "hihat": "HI-HAT", "hh_pedal": "HH PEDAL", "snare": "SNARE",
    "tom_hi": "HI TOM", "kick": "KICK", "tom_mid": "MID TOM", "tom_floor": "FLOOR TOM",
    "crash_r": "R CRASH", "ride": "RIDE",
}  # fmt: skip
JUDGE_FILLS = {
    Judgement.PERFECT: ui.GOLD_FILL,
    Judgement.GOOD: ui.fill_from(JUDGE_COLORS[Judgement.GOOD]),
    Judgement.MISS: ui.fill_from(JUDGE_COLORS[Judgement.MISS]),
}
RAIL_LEFT: ui.Color = (70, 220, 255)  # the neon strips along the rails
RAIL_RIGHT: ui.Color = (255, 70, 190)

Hit = tuple[Judgement, float, "float | None"]  # judgement, wall time, delta


@dataclass(frozen=True)
class Projection:
    """The perspective: depth `u` (0 at the hit line, 1 at the far end) to a
    scale, a screen y and a lane's screen x. Straight lines from the vanishing
    point through the hit line's ends are the road's edges, all the way down
    to the bottom of the footer."""

    hit_y: float
    far_y: float
    cx: float
    hit_half: float  # half the road's width at the hit line
    far_ratio: float = FAR_RATIO

    @property
    def depth_span(self) -> float:
        """Distance from the vanishing point down to the hit line."""
        return (self.hit_y - self.far_y) / (1 - self.far_ratio)

    @property
    def vanish_y(self) -> float:
        return self.hit_y - self.depth_span

    def scale(self, u: float) -> float:
        """How big things are at depth `u`, against their size at the hit line."""
        a = 1 / self.far_ratio - 1
        return 1 / max(1e-6, 1 + a * u)

    def y(self, u: float) -> float:
        return self.vanish_y + self.depth_span * self.scale(u)

    def x(self, offset: float, u: float) -> float:
        """Where something `offset` pixels from the centre at the hit line is at depth `u`."""
        return self.cx + offset * self.scale(u)

    def scale_at_y(self, y: float) -> float:
        """The scale at screen row `y` (also below the hit line, where it passes 1)."""
        return (y - self.vanish_y) / self.depth_span

    def half_width(self, y: float) -> float:
        return self.hit_half * self.scale_at_y(y)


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
        far_y = rect.top + min(px(FAR_TOP), (self.hit_y - rect.top) // 2)
        span = (self.hit_y - far_y) / (1 - FAR_RATIO)
        bottom_half = rect.width / 2 - self.rail_w
        self.proj = Projection(
            self.hit_y, far_y, rect.centerx, bottom_half * span / (span + self.footer_h)
        )
        n = len(layout.lanes)
        self.lane_w = max(4, round(2 * self.proj.hit_half / n))  # at the hit line
        step = 2 * self.proj.hit_half / n
        self._offset = {lane: (i + 0.5 - n / 2) * step for i, lane in enumerate(layout.lanes)}
        self.hits: dict[str, Hit] = {}
        self._key_labels = key_labels or {}
        # Largest judgement text that still sits inside one lane (plus a little).
        room = self.lane_w + px(12)
        self._popup_size = next(
            (s for s in range(34, ui.CAPTION, -1) if text.width("PERFECT", s, True) <= room),
            ui.CAPTION,
        )
        self.s_far = self.proj.scale(1.0)
        self.s_near = self.proj.scale(-px(40) / max(1, self.hit_y - rect.top))
        self._note_base = {
            (lane, ghost): self._make_note(lane, ghost)
            for lane in layout.lanes
            for ghost in (False, True)
        }
        self._sprites: dict[tuple, pygame.Surface] = {}
        self._background = self._make_background()
        self._lit = {lane: self._make_pad(lane, lit=True) for lane in layout.lanes}
        self._beam_pos: dict[str, tuple[int, int]] = {}
        self._beams = {lane: self._make_beam(lane) for lane in layout.lanes}
        self._hit_glow = self._make_hit_glow()
        self._sparks: dict[tuple[str, int], pygame.Surface] = {}
        self._popups: dict[tuple, pygame.Surface] = {}

    # -- geometry ------------------------------------------------------------

    def depth(self, note_time: float, now: float) -> float:
        """0 at the hit line (the note is due now), 1 at the far end."""
        return (self.hit_y - self.y_at(note_time, now)) / (self.hit_y - self.rect.top)

    def note_pos(self, lane: str, note_time: float, now: float) -> tuple[float, float, float]:
        """Screen x, y and scale of a note in `lane` due at `note_time`."""
        u = self.depth(note_time, now)
        s = self.proj.scale(u)
        return (
            self.proj.cx + self._offset[lane] * s,
            self.proj.vanish_y + self.proj.depth_span * s,
            s,
        )

    def lane_x(self, lane: str, y: float) -> float:
        """The middle of `lane` at screen row `y`."""
        return self.proj.cx + self._offset[lane] * self.proj.scale_at_y(y)

    def edge_x(self, y: float) -> tuple[float, float]:
        """The road's left and right edges at screen row `y`."""
        half = self.proj.half_width(y)
        return self.proj.cx - half, self.proj.cx + half

    # -- pre-rendered pieces -------------------------------------------------

    def _make_note(self, lane: str, ghost: bool) -> pygame.Surface:
        """A glossy chip in the lane's colour, at its size on the hit line:
        pedals are wide flat bars, hands are rounder pills."""
        px = self.text.px
        fw: float = self.lane_w * (0.9 if lane in PEDAL_LANES else 0.76)
        fh: float = px(15) if lane in PEDAL_LANES else px(24)
        if ghost:
            fw, fh = fw * 0.62, fh * 0.75
        w, h = max(6, round(fw)), max(4, round(fh))
        c = LANE_COLORS[lane]
        lw = max(1.0, 1.4 * self.text.scale)
        r = h / 2 if lane not in PEDAL_LANES else h * 0.35
        defs = art.linear(
            "n",
            0,
            0,
            0,
            h,
            [
                (0, art.shade(c, 0.65), 1),
                (0.45, c, 1),
                (0.55, art.shade(c, -0.15), 1),
                (1, art.shade(c, -0.55), 1),
            ],
        )
        body = (
            f'<rect x="{lw:.2f}" y="{lw:.2f}" width="{w - 2 * lw:.2f}" height="{h - 2 * lw:.2f}" '
            f'rx="{r:.2f}" fill="url(#n)" stroke="{art.hexc(art.shade(c, -0.7))}" '
            f'stroke-width="{lw:.2f}"/>'
            f'<rect x="{w * 0.14:.2f}" y="{h * 0.16:.2f}" width="{w * 0.72:.2f}" '
            f'height="{h * 0.26:.2f}" rx="{h * 0.13:.2f}" fill="#ffffff" opacity="0.6"/>'
        )
        return svg.render(art.doc(w, h, body, defs), (w, h))

    def _note_sprite(self, lane: str, ghost: bool, s: float) -> pygame.Surface:
        """The note scaled to `s`, from one of NOTE_STEPS pre-scaled copies."""
        k = (s - self.s_far) / max(1e-6, self.s_near - self.s_far)
        step = max(0, min(NOTE_STEPS - 1, round(k * (NOTE_STEPS - 1))))
        key = (lane, ghost, step)
        sprite = self._sprites.get(key)
        if sprite is None:
            base = self._note_base[(lane, ghost)]
            scale = self.s_far + (self.s_near - self.s_far) * step / (NOTE_STEPS - 1)
            w, h = base.get_size()
            sprite = pygame.transform.smoothscale(
                base, (max(2, round(w * scale)), max(2, round(h * scale)))
            )
            self._sprites[key] = sprite
        return sprite

    def _road_svg(self) -> str:
        """The road, its lanes, rails and pads, in the highway's own coordinates."""
        r, px, proj = self.rect, self.text.px, self.proj
        ox, oy = r.left, r.top
        s = self.text.scale
        far, hit, bottom = proj.far_y - oy, proj.hit_y - oy, r.height
        n = len(self.layout.lanes)

        def edge(i: float, y: float) -> float:  # x of lane boundary i (0..n) at local row y
            return proj.cx - ox + (i - n / 2) * (2 * proj.hit_half / n) * proj.scale_at_y(y + oy)

        defs = art.linear(
            "road",
            0,
            far,
            0,
            bottom,
            [
                (0, (3, 4, 12), 0.95),
                ((hit - far) / (bottom - far), (12, 15, 34), 0.92),
                (1, (5, 6, 16), 0.96),
            ],
        )
        body = art.poly([(edge(0, far), far), (edge(n, far), far), (edge(n, bottom), bottom),
                         (edge(0, bottom), bottom)], "url(#road)")  # fmt: skip
        k = (hit - far) / (bottom - far)
        for i, lane in enumerate(self.layout.lanes):
            c = LANE_COLORS[lane]
            defs += art.linear(
                f"t{i}", 0, far, 0, bottom, [(0, c, 0.02), (k, c, 0.17), (1, c, 0.06)]
            )
            body += art.poly(
                [
                    (edge(i, far), far),
                    (edge(i + 1, far), far),
                    (edge(i + 1, bottom), bottom),
                    (edge(i, bottom), bottom),
                ],
                f"url(#t{i})",
            )
        # the hit zone: a warm band across the road
        band = px(18)
        defs += art.linear(
            "hz",
            0,
            hit - band,
            0,
            hit + band,
            [(0, (255, 200, 120), 0), (0.5, (255, 200, 120), 0.16), (1, (255, 200, 120), 0)],
        )
        body += art.poly(
            [
                (edge(0, hit - band), hit - band),
                (edge(n, hit - band), hit - band),
                (edge(n, hit + band), hit + band),
                (edge(0, hit + band), hit + band),
            ],
            "url(#hz)",
        )
        # lane dividers and the coloured string down the middle of each lane
        for i in range(1, n):
            seg = f'x1="{edge(i, far):.2f}" y1="{far}" x2="{edge(i, bottom):.2f}" y2="{bottom}"'
            dark, thin = max(1.5, 3 * s), max(0.8, 1 * s)
            body += (
                f'<line {seg} stroke="#010208" stroke-width="{dark:.2f}" opacity="0.9"/>'
                f'<line {seg} stroke="#56608c" stroke-width="{thin:.2f}" opacity="0.55"/>'
            )
        for i, lane in enumerate(self.layout.lanes):
            string = art.hexc(LANE_COLORS[lane])
            body += (
                f'<line x1="{edge(i + 0.5, far):.2f}" y1="{far}" x2="{edge(i + 0.5, hit):.2f}" '
                f'y2="{hit}" stroke="{string}" stroke-width="{max(1.0, 1.8 * s):.2f}" '
                'opacity="0.4"/>'
            )
        # the far end: a thin bright horizon
        body += (
            f'<line x1="{edge(0, far):.2f}" y1="{far}" x2="{edge(n, far):.2f}" y2="{far}" '
            f'stroke="#9fb4ff" stroke-width="{max(1.0, 2 * s):.2f}" opacity="0.6"/>'
        )
        # steel rails along both edges, with a neon strip on the inside
        rw = self.rail_w
        for side, neon in ((0, RAIL_LEFT), (n, RAIL_RIGHT)):
            out = -1 if side == 0 else 1

            def rail(y: float, d: float, side: float = side, out: int = out) -> float:
                return edge(side, y) + out * d * proj.scale_at_y(y + oy)

            pts = [(rail(far, 0), far), (rail(far, rw), far), (rail(bottom, rw), bottom),
                   (rail(bottom, 0), bottom)]  # fmt: skip
            gid = f"rail{side}"
            defs += art.linear(gid, rail(bottom, 0), 0, rail(bottom, rw), 0, art.steel_stops())
            body += art.poly(pts, f"url(#{gid})", "#14161e", max(1.0, s))
            for width, op in ((5 * s, 0.25), (2.2 * s, 0.9)):
                body += (
                    f'<line x1="{rail(far, 0):.2f}" y1="{far}" x2="{rail(bottom, 0):.2f}" '
                    f'y2="{bottom}" stroke="{art.hexc(neon)}" stroke-width="{max(1.0, width):.2f}" '
                    f'opacity="{op}"/>'
                )
        return art.doc(r.width, r.height, body, defs)

    def _pad_svg(self, lane: str, w: int, h: int, lit: bool) -> str:
        """The target on the hit line: a ring (a bar for pedals), lit when struck."""
        c = LANE_COLORS[lane]
        lw = max(1.5, 3 * self.text.scale)
        cx, cy = w / 2, h / 2
        if lit:
            defs = art.radial(
                "p",
                cx,
                cy,
                w / 2,
                [(0, art.WHITE, 1), (0.45, art.shade(c, 0.5), 0.95), (1, c, 0.0)],
            )
            fill, stroke, op = "url(#p)", art.hexc(art.shade(c, 0.7)), 1.0
        else:
            defs = art.radial("p", cx, cy * 0.8, w / 2, [(0, art.shade(c, -0.5), 0.85),
                                                         (1, (6, 8, 20), 0.9)])  # fmt: skip
            fill, stroke, op = "url(#p)", art.hexc(c), 1.0
        if lane in PEDAL_LANES:
            shape = (
                f'<rect x="{lw:.2f}" y="{h * 0.22:.2f}" width="{w - 2 * lw:.2f}" '
                f'height="{h * 0.56:.2f}" rx="{h * 0.2:.2f}" fill="{fill}" stroke="{stroke}" '
                f'stroke-width="{lw:.2f}" opacity="{op}"/>'
            )
        else:
            shape = (
                f'<ellipse cx="{cx:.2f}" cy="{cy:.2f}" rx="{w / 2 - lw:.2f}" ry="{h / 2 - lw:.2f}" '
                f'fill="{fill}" stroke="{stroke}" stroke-width="{lw:.2f}" opacity="{op}"/>'
            )
        return art.doc(w, h, shape, defs)

    def _pad_size(self, lane: str) -> tuple[int, int]:
        w = round(self.lane_w * (0.9 if lane in PEDAL_LANES else 0.84))
        return max(6, w), max(4, round(w * 0.36))

    def _make_pad(self, lane: str, lit: bool) -> pygame.Surface:
        w, h = self._pad_size(lane)
        return svg.render(self._pad_svg(lane, w, h, lit), (w, h))

    def _make_background(self) -> pygame.Surface:
        """The road, then the idle pads and the footer: icon, name and key per lane."""
        r, px, text = self.rect, self.text.px, self.text
        surf = svg.render(self._road_svg(), r.size).copy()
        for lane in self.layout.lanes:
            pad = self._make_pad(lane, lit=False)
            surf.blit(pad, pad.get_rect(center=(round(self.lane_x(lane, self.hit_y)) - r.left,
                                               self.hit_y - r.top)))  # fmt: skip
        icon_y = self.hit_y + px(50)
        name_y = self.hit_y + px(96)
        key_y = self.hit_y + px(128)
        width_at = 2 * self.proj.hit_half / len(self.layout.lanes)
        for lane in self.layout.lanes:
            color = LANE_COLORS[lane]
            cx = round(self.lane_x(lane, icon_y)) - r.left
            side = min(px(66), round(width_at * self.proj.scale_at_y(icon_y) * 0.8))
            icon = art.icon_surface(ICONS[lane], side, side, color)
            surf.blit(icon, icon.get_rect(center=(cx, icon_y - r.top)))
            room = round(width_at * self.proj.scale_at_y(name_y)) - px(4)
            cx = round(self.lane_x(lane, name_y)) - r.left
            name = (
                LANE_NAMES[lane]
                if text.width(LANE_NAMES[lane], ui.CAPTION, True) <= room
                else LANE_LABELS[lane]
            )
            text.draw(
                surf,
                name,
                ui.CAPTION,
                (cx, name_y - r.top),
                art.shade(color, 0.3),
                "center",
                display=True,
            )
            key = self._key_labels.get(lane)
            if key:
                # a key cap, so the binding reads as "press this" and not as a second name
                cx = round(self.lane_x(lane, key_y)) - r.left
                kw = min(max(px(28), text.width(key, ui.CAPTION) + px(14)), room)
                cap = pygame.Rect(0, 0, kw, px(26))
                cap.center = (cx, key_y - r.top)
                surf.blit(art.keycap_surface(cap.w, cap.h, round(text.scale, 3)), cap)
                text.draw(
                    surf,
                    text.fit(key, ui.CAPTION, kw - px(4)),
                    ui.CAPTION,
                    cap.center,
                    ui.TEXT,
                    "center",
                )
        return surf

    def _make_beam(self, lane: str) -> pygame.Surface:
        """A column of light rising from the hit line up the lane, brightest at the bottom."""
        proj = self.proj
        top_u = 0.45
        y0, y1 = proj.y(top_u), proj.hit_y
        off, half = self._offset[lane], self.proj.hit_half / len(self.layout.lanes)
        xs = [
            proj.x(off - half, top_u),
            proj.x(off + half, top_u),
            proj.cx + off + half,
            proj.cx + off - half,
        ]
        left, right = min(xs), max(xs)
        w, h = max(2, round(right - left)), max(2, round(y1 - y0))
        c = LANE_COLORS[lane]
        defs = art.linear(
            "b", 0, 0, 0, h, [(0, c, 0), (0.7, c, 0.35), (1, art.shade(c, 0.5), 0.75)]
        )
        pts: list[tuple[float, float]] = [
            (xs[0] - left, 0), (xs[1] - left, 0), (xs[2] - left, h), (xs[3] - left, h)
        ]  # fmt: skip
        surf = svg.render(art.doc(w, h, art.poly(pts, "url(#b)"), defs), (w, h)).copy()
        self._beam_pos[lane] = (round(left), round(y0))
        return surf

    def _make_hit_glow(self) -> pygame.Surface:
        """A soft warm haze above and below the hit line."""
        left, right = self.edge_x(self.hit_y)
        w, h = round(right - left) + self.text.px(24), self.text.px(44)
        defs = art.linear("g", 0, 0, 0, h, [(0, (255, 214, 150), 0), (0.5, (255, 220, 160), 0.55),
                                            (1, (255, 214, 150), 0)])  # fmt: skip
        defs += art.linear(
            "x",
            0,
            0,
            w,
            0,
            [(0, art.WHITE, 0), (0.08, art.WHITE, 1), (0.92, art.WHITE, 1), (1, art.WHITE, 0)],
        )
        body = f'<rect x="0" y="0" width="{w}" height="{h}" fill="url(#g)"/>'
        return svg.render(art.doc(w, h, body, defs), (w, h))

    def _spark(self, lane: str, frame: int) -> pygame.Surface:
        """Frame `frame` (0..5) of the burst of light on a hit."""
        key = (lane, frame)
        surf = self._sparks.get(key)
        if surf is None:
            base = self.lane_w * 1.5
            d = max(4, round(base * (0.55 + 0.12 * frame)))
            c = LANE_COLORS[lane]
            surf = pygame.Surface((d, d), pygame.SRCALPHA)
            glow = art.glow_surface(d, c, 1.0)
            surf.blit(glow, (0, 0))
            star = art.icon_surface("sparkle", d * 3 // 4, d * 3 // 4, art.shade(c, 0.3))
            surf.blit(star, star.get_rect(center=(d // 2, d // 2)))
            surf.set_alpha(round(255 * (1 - frame / 6)))
            self._sparks[key] = surf
        return surf

    def _popup(self, judgement: Judgement, size: int) -> pygame.Surface:
        key = (judgement, size)
        surf = self._popups.get(key)
        if surf is None:
            word = judgement.value.upper()
            box = pygame.Rect(
                0, 0, self.text.width(word, size, True) + self.text.px(24), self.text.px(size * 1.4)
            )
            surf = pygame.Surface(box.size, pygame.SRCALPHA)
            ui.fancy(self.text, surf, word, size, box.center, JUDGE_FILLS[judgement], "center",
                     outline=(16, 10, 4))  # fmt: skip
            self._popups[key] = surf
        return surf

    # -- state ---------------------------------------------------------------

    def y_at(self, note_time: float, now: float) -> float:
        """The flat (timing) position of a note: `hit_y` exactly at its time."""
        return self.hit_y - (note_time - now) * self.pps

    def register(
        self, lane: str, judgement: Judgement, wall_time: float, delta_s: float | None = None
    ) -> None:
        """Record a hit or miss so the lane can react to it."""
        self.hits[lane] = (judgement, wall_time, delta_s)

    # -- drawing -------------------------------------------------------------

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
        r, px, proj = self.rect, self.text.px, self.proj
        prev_clip = surface.get_clip()
        surface.set_clip(r)
        surface.blit(self._background, r.topleft)

        # Only what is inside the visible time window gets drawn.
        t_top = now + (self.hit_y - r.top) / self.pps
        t_bottom = now - px(30) / self.pps

        for t, is_bar in grid:
            if t < t_bottom:
                continue
            if t > t_top:
                break
            u = self.depth(t, now)
            s = proj.scale(u)
            y = round(proj.vanish_y + proj.depth_span * s)
            half = proj.hit_half * s
            color = ui.mix(ui.LANE_BASE, ui.BAR_LINE if is_bar else ui.BEAT_LINE, min(1.0, 1.6 - u))
            pygame.draw.line(surface, color, (proj.cx - half, y), (proj.cx + half, y),
                             max(1, round((px(3) if is_bar else px(1.4)) * s)))  # fmt: skip

        if combo >= 4:  # above the far end of the road, in gold
            ui.fancy(self.text, surface, str(combo), COMBO_SIZE, (proj.cx, proj.far_y + px(6)),
                     anchor="midbottom", tabular=True, glow=(255, 140, 30))  # fmt: skip
            ui.fancy(self.text, surface, "COMBO", ui.TITLE, (proj.cx, proj.far_y + px(8)),
                     ui.fill_from((140, 200, 255)), "midtop", outline=(8, 16, 50))  # fmt: skip

        if not self.reduce_motion:
            for lane, (judgement, t_hit, _) in self.hits.items():
                age = wall_time - t_hit
                if judgement is not Judgement.MISS and 0 <= age < FLASH_S:
                    beam = self._beams[lane]
                    beam.set_alpha(round(255 * (1 - ui.ease_out(age / FLASH_S))))
                    surface.blit(beam, self._beam_pos[lane])

        lo = bisect_left(self._times, t_bottom)
        hi = bisect_right(self._times, t_top)
        a = 1 / proj.far_ratio - 1
        k = 1 / self.scroll_seconds
        vy, span, cx = proj.vanish_y, proj.depth_span, proj.cx
        offset = self._offset
        for i in range(hi - 1, lo - 1, -1):  # later notes first, so nearer ones sit on top
            res = results[i]
            if res is Judgement.PERFECT or res is Judgement.GOOD:
                continue
            note = self.notes[i]
            u = (note.time - now) * k
            s = 1 / max(1e-6, 1 + a * u)
            sprite = self._note_sprite(note.lane, note.ghost, s)
            alpha = 55 if res is Judgement.MISS else (150 if note.ghost else 255)
            if u > FADE_FROM:  # ease in at the far end instead of popping into view
                alpha = round(alpha * max(0.0, (1 - u) / (1 - FADE_FROM)))
            sprite.set_alpha(alpha)
            surface.blit(
                sprite,
                sprite.get_rect(center=(round(cx + offset[note.lane] * s), round(vy + span * s))),
            )

        glow = self._hit_glow
        surface.blit(glow, glow.get_rect(center=(proj.cx, self.hit_y)))
        left, right = self.edge_x(self.hit_y)
        pygame.draw.line(surface, (255, 190, 80), (left, self.hit_y), (right, self.hit_y), px(5))
        pygame.draw.line(
            surface, ui.HIT_LINE, (left, self.hit_y), (right, self.hit_y), max(1, px(2))
        )
        self._draw_targets(surface, wall_time)
        self._draw_popups(surface, wall_time)
        surface.set_clip(prev_clip)

    def _draw_targets(self, surface: pygame.Surface, wall_time: float) -> None:
        """Pads on the hit line light up when struck (and burst, unless motion is reduced)."""
        for lane, hit in self.hits.items():
            if hit[0] is Judgement.MISS:
                continue
            age = wall_time - hit[1]
            center = (round(self.lane_x(lane, self.hit_y)), self.hit_y)
            if 0 <= age < FLASH_S:
                lit = self._lit[lane]
                lit.set_alpha(round(255 * (1 - ui.ease_out(age / FLASH_S))))
                surface.blit(lit, lit.get_rect(center=center))
            if not self.reduce_motion and 0 <= age < SPARK_S and hit[0] is not Judgement.STRAY:
                spark = self._spark(lane, min(5, int(age / SPARK_S * 6)))
                surface.blit(spark, spark.get_rect(center=center))

    def _draw_popups(self, surface: pygame.Surface, wall_time: float) -> None:
        """Judgement text in the lane it belongs to, rising and fading."""
        px = self.text.px
        for lane, (judgement, t_hit, delta) in self.hits.items():
            age = wall_time - t_hit
            if judgement is Judgement.STRAY or not 0 <= age < POPUP_S:
                continue
            k = age / POPUP_S
            alpha = round(255 * (1 - k * k))
            y = self.hit_y - px(48) - (0 if self.reduce_motion else px(18) * ui.ease_out(k))
            cx = self.lane_x(lane, y)
            popup = self._popup(judgement, self._popup_size)
            popup.set_alpha(alpha)
            surface.blit(popup, popup.get_rect(center=(round(cx), round(y))))
            if judgement is Judgement.GOOD and delta is not None:
                hint = "EARLY" if delta < 0 else "LATE"
                self.text.draw(
                    surface,
                    hint,
                    ui.CAPTION,
                    (cx, y + px(22)),
                    ui.TEXT,
                    "center",
                    alpha,
                    display=True,
                )
