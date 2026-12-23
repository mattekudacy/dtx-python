"""Shared look: palette, cached text rendering and small drawing helpers."""

from __future__ import annotations

import math
from collections.abc import Sequence
from importlib import resources
from itertools import pairwise

import pygame

from drumgame.game.judge import Judgement

Color = tuple[int, int, int]

BG: Color = (14, 10, 74)
PANEL: Color = (32, 20, 158)
PANEL_EDGE: Color = (132, 140, 255)
TRACK: Color = (15, 9, 84)  # empty bar / gauge background
WELL: Color = (6, 6, 16)  # the black boxes big numbers sit in
TEXT: Color = (255, 255, 255)
TEXT_DIM: Color = (194, 202, 255)  # secondary text; about 7:1 on the indigo panels
TEXT_FAINT: Color = (140, 144, 224)  # placeholders such as leading zeros
INK: Color = (20, 14, 92)  # text on the white cards
INK_DIM: Color = (88, 92, 156)  # secondary text on the white cards
INK_HOT: Color = (198, 40, 0)  # the chosen row's text on a white card
ACCENT: Color = (90, 214, 255)
OK: Color = (90, 240, 130)
WARN: Color = (255, 196, 40)
LABEL: Color = (255, 214, 0)  # small caps headings on the indigo panels ("SCORE")

# Highway surfaces.
LANE_BASE: Color = (6, 6, 14)
LANE_TINT = 0.17  # how much of its colour each lane's background carries
SEPARATOR: Color = (92, 96, 120)
BEAT_LINE: Color = (62, 64, 86)
BAR_LINE: Color = (206, 210, 232)
HIT_LINE: Color = (255, 238, 0)

# Fills for the big display numbers and titles, top to bottom (see fancy): flat
# colour with a harder step near the foot, like screen printing.
Stops = tuple[tuple[float, Color], ...]
GOLD_FILL: Stops = ((0.0, (255, 250, 150)), (0.35, (255, 232, 30)), (0.62, (255, 214, 0)),
                    (0.64, (255, 178, 0)), (1.0, (255, 160, 0)))  # fmt: skip
CHROME_FILL: Stops = ((0.0, (255, 255, 255)), (0.62, (255, 255, 255)), (0.64, (206, 218, 255)),
                      (1.0, (190, 206, 255)))  # fmt: skip
STEEL_FILL: Stops = ((0.0, (72, 74, 104)), (0.5, (58, 60, 88)), (1.0, (50, 52, 78)))
OUTLINE: Color = (18, 8, 84)  # the dark rim round display text

# Type scale, in design pixels (see Text for how they reach the screen). The
# player sits behind a kit, further from the screen than a desk user, so
# nothing informative goes below CAPTION.
CAPTION = 20
BODY = 24
TITLE = 32
VALUE = 44
SCORE = 88
DISPLAY = 150
GRADE = 190

# The design is drawn for this size and scaled to fit the window.
DESIGN_W, DESIGN_H = 1280, 720
# The layout still works when the window is this small in design pixels, which
# is how far a ui_scale above 1 may enlarge things.
MIN_DESIGN_W, MIN_DESIGN_H = 1024, 640

FONT_FILES = {False: "BarlowSemiCondensed-SemiBold.ttf", True: "BarlowSemiCondensed-Bold.ttf"}
# The heavy italic face for titles and big labels in the menus (see theme.py).
DISPLAY_FONT_FILE = "Kanit-BlackItalic.ttf"
BOLD_FROM = VALUE  # sizes from here up use the bold cut
# Barlow's digits and capitals are this fraction of the nominal size taller
# than the face the sizes were first tuned on.
FONT_SIZE_FACTOR = 0.78
DISPLAY_SIZE_FACTOR = 0.66  # Kanit is wider and heavier, so it is set smaller

# Neither face has Japanese, Chinese or Korean glyphs, so text with any of those
# (song titles, mostly) is drawn with a system CJK font if one is installed.
# Bundling one would add many megabytes. Names are as pygame.font.match_font
# spells them: lowercase, no spaces.
CJK_FONT_NAMES = (
    "notosanscjkjp", "notosanscjk", "sourcehansansjp", "sourcehansans", "ipaexgothic",
    "ipagothic", "takaopgothic", "vlgothic", "wenquanyimicrohei", "droidsansfallback", "unifont",
)  # fmt: skip
CJK_SIZE_FACTOR = 0.9  # these fonts' glyphs sit smaller in their em box than Barlow's


def needs_cjk(text: str) -> bool:
    """True if any character is outside what Barlow covers: kana, CJK ideographs,
    Hangul, CJK punctuation and full-width forms."""
    return any(
        0x1100 <= o <= 0x11FF
        or 0x2E80 <= o <= 0xD7AF
        or 0xF900 <= o <= 0xFAFF
        or 0xFF00 <= o <= 0xFFEF
        for o in map(ord, text)
    )


_cjk_path: list[str | None] = []


def cjk_font_path() -> str | None:
    """The first installed CJK font from CJK_FONT_NAMES, looked up once."""
    if not _cjk_path:
        _cjk_path.append(next((p for p in map(pygame.font.match_font, CJK_FONT_NAMES) if p), None))
    return _cjk_path[0]


def fill_from(color: Color) -> Stops:
    """A display-text fill built from one colour: light, then a step to a
    slightly deeper tone near the foot, like the gold."""
    white = (255, 255, 255)
    return ((0.0, mix(color, white, 0.55)), (0.35, mix(color, white, 0.12)), (0.62, color),
            (0.64, mix(color, (0, 0, 0), 0.14)), (1.0, mix(color, (0, 0, 0), 0.2)))  # fmt: skip


def gradient_surface(size: tuple[int, int], stops: Stops) -> pygame.Surface:
    """An opaque-alpha vertical gradient, for tinting glyphs."""
    w, h = size
    surf = pygame.Surface((w, h), pygame.SRCALPHA)
    for y in range(h):
        k = y / max(1, h - 1)
        c = stops[-1][1]
        for (p0, c0), (p1, c1) in pairwise(stops):
            if k <= p1:
                c = mix(c0, c1, max(0.0, (k - p0) / max(1e-9, p1 - p0)))
                break
        surf.fill((*c, 255), (0, y, w, 1))
    return surf


def fit_scale(width: int, height: int, ui_scale: float = 1.0) -> float:
    """Screen pixels per design pixel for a window of this size."""
    fit = min(width / DESIGN_W, height / DESIGN_H)
    largest = min(width / MIN_DESIGN_W, height / MIN_DESIGN_H)
    return max(0.25, min(fit * ui_scale, largest))


LANE_COLORS: dict[str, Color] = {
    "crash_l": (255, 44, 136),
    "hihat": (44, 160, 255),
    "hh_pedal": (232, 96, 226),
    "snare": (255, 226, 0),
    "tom_hi": (40, 230, 70),
    "kick": (152, 104, 255),
    "tom_mid": (255, 58, 58),
    "tom_floor": (255, 146, 24),
    "crash_r": (50, 206, 255),
    "ride": (136, 160, 255),
}
LANE_LABELS: dict[str, str] = {
    "crash_l": "LC", "hihat": "HH", "hh_pedal": "HP", "snare": "SD", "tom_hi": "HT",
    "kick": "BD", "tom_mid": "LT", "tom_floor": "FT", "crash_r": "CY", "ride": "RD",
}  # fmt: skip

JUDGE_COLORS: dict[Judgement, Color] = {
    Judgement.PERFECT: (255, 226, 0),
    Judgement.GOOD: (90, 240, 130),
    Judgement.MISS: (255, 92, 92),
    Judgement.STRAY: (170, 172, 220),
}


def mix(a: Color, b: Color, t: float) -> Color:
    """Blend from `a` (t=0) to `b` (t=1)."""
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b, strict=True))  # type: ignore[return-value]


class Text:
    """Text rendering and the design-to-screen scale.

    All sizes and distances in the UI code are design pixels; `px` converts
    them. Rendered text is cached, because the HUD redraws every frame.
    """

    def __init__(self, scale: float = 1.0) -> None:
        self.scale = scale
        self._fonts: dict[tuple[int, bool], pygame.font.Font] = {}
        self._cjk: dict[int, pygame.font.Font] = {}
        self._cache: dict[tuple, pygame.Surface] = {}
        self._cells: dict[int, int] = {}
        self._fancy: dict[tuple, Part] = {}
        self._widths: dict[tuple, int] = {}
        self._fits: dict[tuple, str] = {}
        self._fancy_cells: dict[int, int] = {}

    def px(self, n: float) -> int:
        """Design pixels to screen pixels; never rounds a visible size to 0."""
        v = round(n * self.scale)
        return v if v or not n else (1 if n > 0 else -1)

    def font(self, size: int, display: bool = False) -> pygame.font.Font:
        key = (size, display)
        if key not in self._fonts:
            factor = DISPLAY_SIZE_FACTOR if display else FONT_SIZE_FACTOR
            real = max(8, round(size * self.scale * factor))
            name = DISPLAY_FONT_FILE if display else FONT_FILES[size >= BOLD_FROM]
            try:
                path = resources.files("drumgame").joinpath("data/fonts", name)
                with resources.as_file(path) as f:
                    self._fonts[key] = pygame.font.Font(str(f), real)
            except (OSError, pygame.error):  # font file missing: pygame's default
                self._fonts[key] = pygame.font.Font(None, round(size * self.scale))
        return self._fonts[key]

    def font_for(self, text: str, size: int, display: bool = False) -> pygame.font.Font:
        """The font that can draw `text`: Barlow, or a system CJK font for CJK text."""
        if not needs_cjk(text):
            return self.font(size, display)
        if size not in self._cjk:
            path = cjk_font_path()
            real = max(8, round(size * self.scale * FONT_SIZE_FACTOR * CJK_SIZE_FACTOR))
            try:
                self._cjk[size] = pygame.font.Font(path, real) if path else self.font(size)
            except (OSError, pygame.error):
                self._cjk[size] = self.font(size)
        return self._cjk[size]

    def has_cjk(self) -> bool:
        """Whether a system font that can draw Japanese is installed. Without
        one, decorative Japanese is left out rather than drawn as boxes."""
        return cjk_font_path() is not None

    def render(
        self,
        text: str,
        size: int,
        color: Color = TEXT,
        alpha: int = 255,
        display: bool = False,
    ) -> pygame.Surface:
        alpha = min(255, alpha | 15)  # 16 steps are plenty and keep the cache small
        key = (text, size, color, alpha, display)
        surf = self._cache.get(key)
        if surf is None:
            if len(self._cache) > 1500:
                self._cache.clear()
            surf = self.font_for(text, size, display).render(text, True, color)
            if alpha < 255:
                surf.set_alpha(alpha)
            self._cache[key] = surf
        return surf

    def draw(
        self,
        target: pygame.Surface,
        text: str,
        size: int,
        pos: tuple[float, float],
        color: Color = TEXT,
        anchor: str = "topleft",
        alpha: int = 255,
        display: bool = False,
    ) -> pygame.Rect:
        surf = self.render(text, size, color, alpha, display)
        rect = surf.get_rect(**{anchor: (round(pos[0]), round(pos[1]))})
        target.blit(surf, rect)
        return rect

    def width(self, text: str, size: int, display: bool = False) -> int:
        """How many pixels wide `text` is drawn (remembered: menus ask every frame)."""
        key = (text, size, display)
        w = self._widths.get(key)
        if w is None:
            if len(self._widths) > 3000:
                self._widths.clear()
            w = self._widths[key] = self.font_for(text, size, display).size(text)[0]
        return w

    def fit(self, text: str, size: int, width: int, display: bool = False) -> str:
        """Shorten with an ellipsis until the text fits in `width` pixels."""
        key = (text, size, width, display)
        done = self._fits.get(key)
        if done is not None:
            return done
        if len(self._fits) > 2000:
            self._fits.clear()
        short = text
        if self.width(text, size, display) > width:
            font = self.font_for(text, size, display)
            while len(short) > 1 and font.size(short + "...")[0] > width:
                short = short[:-1]
            short = short.rstrip() + "..."
        self._fits[key] = short
        return short

    def _digit_cell(self, size: int) -> int:
        if size not in self._cells:
            self._cells[size] = max(self.font(size).size(d)[0] for d in "0123456789")
        return self._cells[size]

    def tabular(
        self,
        target: pygame.Surface,
        text: str,
        size: int,
        pos: tuple[float, float],
        color: Color = TEXT,
        align: str = "left",
        faint: int = 0,
    ) -> int:
        """Draw text with every digit in a fixed-width cell, so changing
        numbers never shift their neighbours. `pos` is the top-left corner,
        or the top-right with align="right". The first `faint` characters
        are drawn in the placeholder colour. Returns the width drawn.
        """
        font, cell = self.font(size), self._digit_cell(size)
        widths = [cell if ch.isdigit() else font.size(ch)[0] for ch in text]
        x = round(pos[0]) - (sum(widths) if align == "right" else 0)
        y = round(pos[1])
        for i, (ch, w) in enumerate(zip(text, widths, strict=True)):
            surf = self.render(ch, size, TEXT_FAINT if i < faint else color)
            target.blit(surf, surf.get_rect(midtop=(x + w // 2, y)))
            x += w
        return sum(widths)


Part = tuple[pygame.Surface, pygame.Surface, int]  # outline, fill, outline radius


def _fancy_parts(
    text: Text, string: str, size: int, fill: Stops, outline: Color, glow: Color | None
) -> Part:
    """The outline (with a little extrusion below it, and an optional soft
    glow) and the gradient fill of `string`, the same size, so a row of them
    can be drawn outlines first and fills on top."""
    font = text.font_for(string, size, display=True)
    glyph = font.render(string, True, (255, 255, 255))
    gw, gh = glyph.get_size()
    r = max(1, round(font.get_height() * 0.05))
    depth = max(1, r // 2)
    margin = 3 * r if glow else r
    w, h = gw + 2 * margin, gh + 2 * margin + depth
    edge = pygame.Surface((w, h), pygame.SRCALPHA)
    dark = font.render(string, True, outline)
    ring = [
        (round(rr * math.cos(a)), round(rr * math.sin(a)))
        for rr in {r, max(1, r // 2)}
        for a in (i * math.pi / 8 for i in range(16))
    ]
    for dy in range(depth + 1):
        for ox, oy in ring:
            edge.blit(dark, (margin + ox, margin + oy + dy))
    if glow:
        halo = edge.copy()
        halo.fill((*glow, 0), special_flags=pygame.BLEND_RGBA_MAX)  # colour only
        halo.fill((255, 255, 255, 150), special_flags=pygame.BLEND_RGBA_MULT)
        small = pygame.transform.smoothscale(halo, (max(1, w // 6), max(1, h // 6)))
        halo = pygame.transform.smoothscale(small, (w, h))
        halo.blit(edge, (0, 0))
        edge = halo
    tint = gradient_surface((gw, gh), fill)
    tint.blit(glyph, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
    face = pygame.Surface((w, h), pygame.SRCALPHA)
    face.blit(tint, (margin, margin))
    return edge, face, margin


def fancy(
    text: Text,
    target: pygame.Surface,
    string: str,
    size: int,
    pos: tuple[float, float],
    fill: Stops = GOLD_FILL,
    anchor: str = "topleft",
    outline: Color = OUTLINE,
    tabular: bool = False,
    faint: int = 0,
    glow: Color | None = None,
    lifts: Sequence[int] = (),
) -> pygame.Rect:
    """Big display text: the italic face with a gradient `fill`, a dark outline
    and, with `glow`, a soft halo. With `tabular` every digit sits in a
    fixed-width cell (scores and combos that change do not jiggle) and the
    first `faint` characters are drawn in dim steel. `lifts` raises each
    character (of a tabular string) by that many pixels. Returns the rect of the
    text itself (without the outline). Every piece is cached."""
    cache = text._fancy
    if len(cache) > 400:
        cache.clear()
    chars = list(string) if tabular else [string]
    font = text.font(size, True)
    if tabular and size not in text._fancy_cells:
        text._fancy_cells[size] = max(font.size(d)[0] for d in "0123456789")
    cell = text._fancy_cells.get(size, 0)
    parts = []
    for i, ch in enumerate(chars):
        f = STEEL_FILL if i < faint else fill
        key = (ch, size, f, outline, glow)
        part = cache.get(key)
        if part is None:
            part = cache[key] = _fancy_parts(text, ch, size, f, outline, glow)
        adv = cell if tabular and ch.isdigit() else text.font_for(ch, size, True).size(ch)[0]
        parts.append((part, adv))
    width = sum(adv for _part, adv in parts)
    first = parts[0][0]
    m = first[2]
    height = first[1].get_height() - 2 * m
    box = pygame.Rect(0, 0, width, height)
    setattr(box, anchor, (round(pos[0]), round(pos[1])))
    for layer in (0, 1):
        x = box.left
        for i, ((edge, face, margin), adv) in enumerate(parts):
            lift = lifts[i] if i < len(lifts) else 0
            surf = edge if layer == 0 else face
            ox = x + (adv - (surf.get_width() - 2 * margin)) // 2 - margin
            target.blit(surf, (ox, box.top - margin - lift))
            x += adv
    return box


def ease_out(k: float) -> float:
    """Cubic ease-out over 0..1: fast at first, settling at the end."""
    k = max(0.0, min(1.0, k))
    return 1 - (1 - k) ** 3


def bar(
    target: pygame.Surface, rect: pygame.Rect, fraction: float, color: Color, track: Color = TRACK
) -> None:
    radius = rect.height // 2
    pygame.draw.rect(target, track, rect, border_radius=radius)
    w = round(rect.width * max(0.0, min(1.0, fraction)))
    if w > 0:
        fill = pygame.Rect(rect.left, rect.top, max(w, rect.height), rect.height)
        pygame.draw.rect(target, color, fill, border_radius=radius)


def panel(target: pygame.Surface, rect: pygame.Rect, radius: int = 10) -> None:
    pygame.draw.rect(target, PANEL, rect, border_radius=radius)
    pygame.draw.rect(target, PANEL_EDGE, rect, 1, border_radius=radius)


def timing_meter(
    target: pygame.Surface,
    text: Text,
    rect: pygame.Rect,
    deltas: list[float] | tuple[float, ...],
    perfect_s: float,
    good_s: float,
    history: int = 24,
    empty_caption: str = "Timing appears here once you hit a note",
    show_average: bool = True,
) -> None:
    """Recent hits on an early-to-late scale, with their average in words.

    `deltas` are hit time minus note time in seconds, oldest first.
    """
    px = text.px
    if deltas and not show_average:
        pass
    elif deltas:
        avg = sum(deltas) / len(deltas) * 1000
        side = "late" if avg > 0 else "early"
        label = "On the beat" if abs(avg) < 5 else f"{abs(avg):.0f} ms {side} on average"
        text.tabular(target, label, CAPTION, rect.topleft)
    else:
        text.draw(target, text.fit(empty_caption, CAPTION, rect.width), CAPTION, rect.topleft,
                  TEXT_DIM)  # fmt: skip
    track = pygame.Rect(rect.left, rect.top + px(28), rect.width, px(18))
    pygame.draw.rect(target, TRACK, track, border_radius=px(4))
    half = track.width / 2
    perfect_w = round(half * perfect_s / good_s)
    zone = pygame.Rect(track.centerx - perfect_w, track.top, perfect_w * 2, track.height)
    pygame.draw.rect(target, mix(TRACK, JUDGE_COLORS[Judgement.PERFECT], 0.16), zone)
    pygame.draw.line(
        target, TEXT_DIM, (track.centerx, track.top - px(3)),
        (track.centerx, track.bottom + px(2)), max(1, px(1)),
    )  # fmt: skip
    count = len(deltas)
    for i, delta in enumerate(deltas):  # oldest first, so the newest sits on top
        k = max(-1.0, min(1.0, delta / good_s))
        tx = round(track.centerx + k * (half - px(2)))
        judgement = Judgement.PERFECT if abs(delta) <= perfect_s else Judgement.GOOD
        age = min(1.0, (count - 1 - i) / history)
        color = mix(JUDGE_COLORS[judgement], TRACK, 0.75 * age)
        pygame.draw.line(target, color, (tx, track.top + px(2)), (tx, track.bottom - px(3)), px(3))
    text.draw(target, "early", CAPTION, (track.left, track.bottom + px(4)), TEXT_DIM)
    text.draw(target, "late", CAPTION, (track.right, track.bottom + px(4)), TEXT_DIM, "topright")
