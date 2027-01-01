"""The drum kit on the title screen: one double-bass kit drawn from a little above,
half of it on each side of the mascot, in the mascot's style: ink lines, hard-edged
light and shade, and a white sticker outline round the whole.

Each piece is SVG written here in design pixels around its own anchor (the middle of
a drum's head or of a cymbal). A piece is kept as two pictures, its white edge and
its face. Drawing every edge first and every face on top makes one outline round the
kit instead of one round each piece, and the pieces can still move by themselves.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import pygame

from drumgame.game import art, svg, ui
from drumgame.game.art import Color, Point, poly

LINE: Color = (26, 14, 44)  # the ink of the drawing
LINE_W = 2.6
WHITE_EDGE = 5.0  # how thick the sticker outline is...
NAVY_EDGE = 1.6  # ...and the thin dark line outside it
SHELL: tuple[Color, ...] = ((92, 4, 34), (206, 16, 48), (255, 92, 84), (150, 6, 40))
BRONZE: tuple[Color, ...] = ((142, 78, 12), (236, 160, 24), (255, 238, 150), (255, 200, 48))

Box = tuple[float, float, float, float]


# -- small shapes ----------------------------------------------------------------


def _ink(width: float = LINE_W) -> str:
    return f'stroke="{art.hexc(LINE)}" stroke-width="{width:.2f}" stroke-linejoin="round"'


def _ellipse(cx: float, cy: float, rx: float, ry: float, fill: str, extra: str = "") -> str:
    return (
        f'<ellipse cx="{cx:.2f}" cy="{cy:.2f}" rx="{rx:.2f}" ry="{ry:.2f}" fill="{fill}" {extra}/>'
    )


def _path(d: str, fill: str, extra: str = "") -> str:
    return f'<path d="{d}" fill="{fill}" {extra}/>'


def _across(gid: str, x0: float, x1: float, spec: list[tuple[float, Color]]) -> str:
    return art.linear(gid, x0, 0, x1, 0, [(o, c, 1.0) for o, c in spec])


CHROME: list[tuple[float, Color]] = [
    (0.0, (70, 76, 112)), (0.18, (196, 206, 232)), (0.34, (255, 255, 255)),
    (0.5, (208, 216, 238)), (0.62, (104, 112, 152)), (0.8, (176, 186, 218)), (1.0, (66, 70, 104)),
]  # fmt: skip


def _tube(a: Point, b: Point, width: float) -> str:
    """A chrome rod: ink, metal, a dark side and a light one."""
    (x0, y0), (x1, y1) = a, b
    length = max(1e-6, math.hypot(x1 - x0, y1 - y0))
    nx, ny = -(y1 - y0) / length, (x1 - x0) / length
    if nx > 0:  # the light is on the left
        nx, ny = -nx, -ny
    out = ""
    for tone, wide, shift in (
        (LINE, width + 2 * LINE_W * 0.8, 0.0),
        ((112, 120, 160), width, 0.0),
        ((206, 214, 238), width * 0.62, 0.16),
        ((255, 255, 255), width * 0.24, 0.22),
    ):
        sx, sy = nx * width * shift, ny * width * shift
        out += (
            f'<line x1="{x0 + sx:.2f}" y1="{y0 + sy:.2f}" x2="{x1 + sx:.2f}" y2="{y1 + sy:.2f}" '
            f'stroke="{art.hexc(tone)}" stroke-width="{wide:.2f}" stroke-linecap="round"/>'
        )
    return out


def _block(x: float, y: float, w: float, h: float, fill: str = "url(#chrome)", r: float = 2) -> str:
    return (
        f'<rect x="{x - w / 2:.2f}" y="{y - h / 2:.2f}" width="{w:.2f}" height="{h:.2f}" '
        f'rx="{r}" fill="{fill}" {_ink(1.8)}/>'
    )


def _collar(x: float, y: float, w: float = 16, h: float = 14) -> str:
    """A joint on a stand, with its wing nut."""
    return (
        _tube((x + w * 0.4, y), (x + w * 1.05, y - 3), 5)
        + _block(x, y, w, h, "#7a83b0", 3)
        + _block(x - w * 0.12, y, w * 0.4, h - 4, "#e8ecfa", 1)
    )


def _tripod(x: float, top: float, floor: float, spread: float) -> str:
    """The foot of a stand: three braced legs with rubber tips."""
    knee = top + (floor - top) * 0.62
    out = ""
    for reach, back in ((0.12, 6.0), (-1.0, 0.0), (1.0, 0.0)):  # the far leg first
        foot = (x + spread * reach, floor - back)
        half = (x + spread * reach * 0.56, top + (foot[1] - top) * 0.56)
        out += _tube((x, knee + 8), half, 4)
        out += _tube((x, top), foot, 6.5)
        out += _ellipse(foot[0], foot[1], 8, 5.5, "#2b2550", _ink(2))
    return out + _collar(x, top, 17, 15) + _tube((x, top + 8), (x, knee + 12), 8)


# -- drums -----------------------------------------------------------------------


def _arc(rx: float, ry: float, y: float, back: bool = False) -> str:
    """Half an ellipse from where the pen is to the other side."""
    return f"A {rx:.2f} {ry:.2f} 0 0 {1 if back else 0} {'-' if back else ''}{rx:.2f} {y:.2f}"


def _band(rx: float, ry: float, y0: float, y1: float) -> str:
    """The front of a hoop: between two half ellipses."""
    return (
        f"M {-rx:.2f} {y0:.2f} A {rx:.2f} {ry:.2f} 0 0 0 {rx:.2f} {y0:.2f} L {rx:.2f} {y1:.2f} "
        f"A {rx:.2f} {ry:.2f} 0 0 1 {-rx:.2f} {y1:.2f} Z"
    )


def drum_body(d: float, depth: float, flat: float, lugs: int, chrome: bool = False) -> str:
    """A drum standing upright, its head's middle at 0,0. `flat` is how much of a
    circle's height is left of the head as seen from here."""
    rx, ry = d / 2, d / 2 * flat
    hoop = max(8.0, d * 0.07)
    out_rx = rx + 4  # the hoops stand proud of the shell
    dark, base, light, deep = SHELL
    if chrome:
        dark, base, light, deep = (72, 78, 116), (176, 186, 218), (255, 255, 255), (104, 112, 152)
    defs = "<defs>" + _across(
        "shell", -rx, rx,
        [(0, dark), (0.1, base), (0.25, base), (0.32, light), (0.4, base), (0.7, base),
         (0.86, deep), (0.96, dark), (1, base)],
    )  # fmt: skip
    defs += _across("chrome", -out_rx, out_rx, CHROME)
    defs += art.linear("head", -rx * 0.6, -ry, rx * 0.5, ry,
                       [(0, (214, 220, 240), 1), (0.4, (255, 255, 255), 1),
                        (1, (236, 234, 240), 1)]) + "</defs>"  # fmt: skip
    # the lower hoop goes all the way round: this much of it is behind the shell
    body = _ellipse(0, depth - hoop * 0.4, out_rx, ry + 1, "#7a83b0", _ink())
    body += _path(_band(rx, ry, 0, depth), "url(#shell)", _ink())
    # shade cast by the top hoop, and the turning-away side, in one hard step
    body += _path(_band(rx - 1, ry, hoop, hoop + depth * 0.13), art.hexc(LINE), 'opacity="0.42"')
    side = (
        f"M {rx * 0.72:.1f} {ry * 0.69:.1f} L {rx * 0.72:.1f} {depth + ry * 0.69:.1f} "
        f"A {rx:.1f} {ry:.1f} 0 0 0 {rx:.1f} {depth:.1f} L {rx:.1f} 0 Z"
    )
    body += _path(side, art.hexc(LINE), 'opacity="0.26"')
    for i in range(lugs):
        a = math.radians(-68 + 136 * i / (lugs - 1))
        x, dy, thin = rx * math.sin(a), ry * math.cos(a), 0.45 + 0.55 * math.cos(a)
        top, foot = dy + hoop, dy + depth - hoop * 0.3
        middle, tall = (top + foot) / 2, (foot - top) * (0.62 if depth < d * 0.5 else 0.4)
        body += _tube((x, top), (x, foot), 2.6 * thin)  # the tension rod
        wide = d * 0.075 * thin
        body += _block(x, middle, wide, tall, "#b9c3e4", 3)
        body += _block(x - wide * 0.1, middle, wide * 0.42, tall - 5, "#ffffff", 1.5)
    body += _path(_band(out_rx, ry + 1, depth - hoop * 0.4, depth + hoop * 0.6),
                  "url(#chrome)", _ink())  # fmt: skip
    # the top hoop: its front, its upper edge, then the head sunk inside it
    body += _path(_band(out_rx, ry + 2, 0, hoop), "url(#chrome)", _ink())
    for i in range(lugs):
        a = math.radians(-68 + 136 * i / (lugs - 1))
        x, dy = out_rx * math.sin(a), (ry + 2) * math.cos(a)
        body += _block(x, dy + hoop * 0.5, d * 0.05 * (0.5 + 0.5 * math.cos(a)), hoop * 1.15,
                       "#eef1fb", 1.5)  # fmt: skip
    body += _ellipse(0, 0, out_rx, ry + 2, "#dfe5f6", _ink())
    body += _ellipse(0, 1.2, rx - 3, ry - 2.5, "#8088b4", _ink(1.8))
    body += _ellipse(0, 3, rx - 5, ry - 4.5, "url(#head)")
    body += _ellipse(-rx * 0.1, ry * 0.12, rx * 0.5, ry * 0.46, "#dcdfec", 'opacity="0.7"')
    glint = (
        f"M {-rx * 0.8:.1f} {ry * 0.08:.1f} Q {-rx * 0.62:.1f} {-ry * 0.62:.1f} "
        f"{-rx * 0.12:.1f} {-ry * 0.74:.1f} Q {-rx * 0.5:.1f} {-ry * 0.44:.1f} "
        f"{-rx * 0.8:.1f} {ry * 0.08:.1f} Z"
    )
    return defs + body + _path(glint, "#ffffff")


def _badge(y: float, r: float) -> str:
    return _ellipse(0, y, r, r * 0.8, "#ffd200", _ink(1.8)) + _ellipse(0, y, r * 0.5, r * 0.36,
                                                                       "#ff5418")  # fmt: skip


def floor_legs(d: float, depth: float, floor: float) -> tuple[str, str]:
    """A floor tom's legs: the one behind the drum, and the two in front."""
    far = _tube((d * 0.12, depth * 0.6), (d * 0.12, floor - 12), 6)
    near = ""
    for side in (-1, 1):
        x = side * d * 0.44
        near += _tube((x, depth * 0.42), (x, floor - 10), 6.5)
        near += _tube((x, floor - 12), (x + side * 7, floor - 2), 6.5)
        near += _ellipse(x + side * 8, floor - 1, 7.5, 5.5, "#2b2550", _ink(2))
        near += _block(x, depth * 0.62, 17, 26, "#b9c3e4", 3) + _block(x - 2, depth * 0.62, 6, 20,
                                                                      "#ffffff", 1.5)  # fmt: skip
    return far, near


def _hull(points: list[Point]) -> list[Point]:
    """The convex outline of `points`."""

    def half(ordered: list[Point]) -> list[Point]:
        out: list[Point] = []
        for p in ordered:
            while (
                len(out) > 1
                and (
                    (out[-1][0] - out[-2][0]) * (p[1] - out[-2][1])
                    - (out[-1][1] - out[-2][1]) * (p[0] - out[-2][0])
                )
                <= 0
            ):
                out.pop()
            out.append(p)
        return out[:-1]

    ordered = sorted(points)
    return half(ordered) + half(ordered[::-1])


KICK_FACE = 0.93  # how much of a circle's width is left of the turned front


def kick_body(r: float, lean: int, floor: float) -> str:
    """A bass drum from the front, turned a little so that its shell shows on the
    `lean` side (-1 left, 1 right). The mark goes on its head afterwards."""
    rx, ry = r * KICK_FACE, r
    dx, dy = lean * r * 0.42, -r * 0.08  # to the far end of the shell

    def ring(cx: float, cy: float, k: float) -> list[Point]:
        turn = [i * math.tau / 48 for i in range(48)]
        return [(cx + rx * k * math.cos(a), cy + ry * k * math.sin(a)) for a in turn]

    dark, base, light, deep = SHELL
    defs = "<defs>" + art.linear(
        "shell", 0, -ry, 0, ry,
        [(0, base, 1), (0.1, light, 1), (0.2, base, 1), (0.55, base, 1), (0.75, deep, 1),
         (1, dark, 1)],
    )  # fmt: skip
    defs += art.linear("hoop", -rx, -ry, rx, ry,
                       [(0, (255, 120, 96), 1), (0.3, (214, 20, 50), 1), (0.7, (150, 6, 40), 1),
                        (1, (84, 4, 32), 1)])  # fmt: skip
    defs += art.radial("head", -rx * 0.25, -ry * 0.3, r * 1.25,
                       [(0, (255, 255, 255), 1), (0.6, (250, 248, 252), 1),
                        (1, (206, 212, 236), 1)]) + "</defs>"  # fmt: skip
    body = ""
    for side in (-1, 1):  # the spurs that stop it creeping
        foot = (side * rx * 1.06 + dx * 0.4, floor)
        body += _tube((side * rx * 0.8 + dx * 0.5, ry * 0.42), foot, 6.5)
        body += _ellipse(foot[0], foot[1], 7, 5, "#2b2550", _ink(2))
    body += poly(_hull(ring(dx, dy, 0.93) + ring(dx * 0.1, 0, 0.95)), "url(#shell)",
                 art.hexc(LINE), LINE_W, join="round")  # fmt: skip
    for degrees in (-62, -30, 2, 34, 62):  # lugs along the shell that shows
        t = math.radians(degrees)
        x = lean * rx * 0.95 * math.cos(t) + dx * 0.5
        y = ry * 0.95 * math.sin(t) + dy * 0.5
        body += _tube((x - dx * 0.4, y), (x + dx * 0.36, y + dy * 0.7), 3)
        body += _block(x, y, r * 0.17, r * 0.1, "#dfe5f6", 3)
    body += _ellipse(0, 0, rx, ry, "url(#hoop)", _ink(3))
    body += _ellipse(0, 0, rx * 0.965, ry * 0.965, "none",
                     'stroke="#ff9c84" stroke-width="1.6" opacity="0.7"')  # fmt: skip
    body += _ellipse(0, 0, rx * 0.875, ry * 0.875, "#c9d2ec", _ink(2.2))
    body += _ellipse(0, 0, rx * 0.84, ry * 0.84, "url(#head)", _ink(1.4))
    shade = (
        f"M {rx * 0.6:.1f} {-ry * 0.58:.1f} A {rx * 0.84:.1f} {ry * 0.84:.1f} 0 0 1 "
        f"{-rx * 0.3:.1f} {ry * 0.785:.1f} A {rx * 0.95:.1f} {ry * 0.95:.1f} 0 0 0 "
        f"{rx * 0.6:.1f} {-ry * 0.58:.1f} Z"
    )
    body += _path(shade, "#aab4dc", 'opacity="0.75"')
    for i in range(8):  # claws holding the hoop
        a = math.radians(22.5 + 45 * i)
        cx, cy = rx * 0.955 * math.cos(a), ry * 0.955 * math.sin(a)
        turn = math.degrees(math.atan2(cy, cx))
        body += (
            f'<g transform="translate({cx:.2f} {cy:.2f}) rotate({turn:.2f})">'
            f"{_block(0, 0, r * 0.17, r * 0.12, '#b9c3e4', 3)}"
            f"{_block(0, -r * 0.012, r * 0.12, r * 0.04, '#ffffff', 1.5)}</g>"
        )
    return defs + body


# -- cymbals ---------------------------------------------------------------------


def cymbal_body(w: float, flat: float, bell: bool = True, under: bool = False) -> str:
    """A cymbal, the middle of its bow at 0,0. `under` is a hi-hat's lower one,
    which lies the other way up and only shows its rim."""
    rx, ry = w / 2, w / 2 * flat
    dark, base, light, warm = BRONZE
    defs = "<defs>" + _across(
        "bow",
        -rx,
        rx,
        [(0, dark), (0.14, base), (0.34, warm), (0.6, base), (0.85, base), (1, dark)],
    )
    defs += _across("edge", -rx, rx, [(0, (92, 44, 6)), (0.3, light), (0.42, warm),
                                      (0.7, dark), (1, (92, 44, 6))]) + "</defs>"  # fmt: skip
    body = _ellipse(0, 3.4, rx, ry, "url(#edge)", _ink())  # the thickness of the metal
    body += _ellipse(0, 0, rx, ry, "url(#bow)", _ink(1.6))

    def ray(a: float, spread: float, tone: str, opacity: float) -> str:
        """Light fans out from the middle of turned metal, on both sides."""
        out = ""
        for half in (0, 180):
            edge = [math.radians(a + half + spread * k / 4) for k in range(-4, 5)]
            rim = [(rx * 0.985 * math.cos(t), ry * 0.97 * math.sin(t)) for t in edge]
            out += poly([(0, -2), *rim], tone, opacity=opacity)
        return out

    body += ray(-152, 17, art.hexc(light), 0.85) + ray(-150, 6, "#ffffff", 0.9)
    body += ray(-100, 15, art.hexc(dark), 0.35) + ray(-30, 12, art.hexc(dark), 0.4)
    body += ray(-58, 5, art.hexc(light), 0.6)
    for i, k in enumerate((0.92, 0.82, 0.72, 0.62, 0.52, 0.42, 0.33)):  # lathe marks
        body += _ellipse(0, -0.6, rx * k, ry * k, "none",
                         f'stroke="{art.hexc((116, 58, 4))}" stroke-width="{1.5 if i % 2 else 0.9}"'
                         ' opacity="0.55"')  # fmt: skip
    if under or not bell:
        return defs + body
    b, tall = rx * 0.21, rx * 0.15
    dome = (
        f"M {-b:.1f} 0 C {-b * 0.86:.1f} {-tall * 1.25:.1f} {b * 0.86:.1f} {-tall * 1.25:.1f} "
        f"{b:.1f} 0 A {b:.1f} {b * flat * 1.1:.1f} 0 0 1 {-b:.1f} 0 Z"
    )
    body += _ellipse(0, 1, b * 1.22, b * flat * 1.6, art.hexc((116, 58, 4)), 'opacity="0.45"')
    body += _path(dome, art.hexc(warm), _ink(2))
    body += _path(
        f"M {b * 0.2:.1f} {-tall * 0.9:.1f} C {b * 0.7:.1f} {-tall * 0.8:.1f} {b * 0.86:.1f} "
        f"{-tall * 0.3:.1f} {b * 0.94:.1f} 0 A {b:.1f} {b * flat:.1f} 0 0 1 {b * 0.1:.1f} "
        f"{b * flat:.1f} Q {b * 0.6:.1f} {-tall * 0.2:.1f} {b * 0.2:.1f} {-tall * 0.9:.1f} Z",
        art.hexc(dark), 'opacity="0.5"',
    )  # fmt: skip
    body += _ellipse(-b * 0.42, -tall * 0.5, b * 0.24, tall * 0.2, "#ffffff")
    return defs + body


def cymbal_top(rise: float) -> str:
    """What holds a cymbal down: felt, and the end of the rod with its wing nut."""
    return (
        _tube((0, -rise), (0, -rise - 15), 4.5)
        + _block(0, -rise, 15, 7, "#e4322c", 3)
        + _block(0, -rise - 8, 18, 5.5, "#dfe5f6", 2.5)
    )


# -- pictures --------------------------------------------------------------------


@dataclass
class Picture:
    """One drawing in one position: its face and its sticker edge, the same size,
    and where the anchor is in them."""

    face: pygame.Surface
    edge: pygame.Surface
    anchor: tuple[int, int]


def outlined(face: pygame.Surface, scale: float) -> pygame.Surface:
    """The white edge, and the thin navy one round it, that go behind `face`."""
    out = pygame.Surface(face.get_size(), pygame.SRCALPHA)
    white = max(1.5, WHITE_EDGE * scale)
    for color, r in ((art.INK, white + max(1.0, NAVY_EDGE * scale)), (art.WHITE, white)):
        flat = face.copy()
        flat.fill((*color, 0), special_flags=pygame.BLEND_RGBA_MAX)
        flat.fill((*color, 255), special_flags=pygame.BLEND_RGBA_MIN)
        for i in range(20):
            a = i * math.tau / 20
            out.blit(flat, (round(r * math.cos(a)), round(r * math.sin(a))))
    return out


def picture(body: str, box: Box, scale: float, turn: float = 0.0) -> Picture:
    """`body` drawn at `scale`, turned `turn` degrees about its anchor."""
    margin = WHITE_EDGE + NAVY_EDGE + 4
    x0, y0, x1, y1 = box[0] - margin, box[1] - margin, box[2] + margin, box[3] + margin
    w, h = max(1, round((x1 - x0) * scale)), max(1, round((y1 - y0) * scale))
    text = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" '
        f'viewBox="{x0:.2f} {y0:.2f} {w / scale:.2f} {h / scale:.2f}">'
        f'<g transform="rotate({turn:.2f})">{body}</g></svg>'
    )
    # gradients are measured before the group is turned, so they turn with it
    face = svg.rasterise(text, (w, h))
    return Picture(face, outlined(face, scale), (round(-x0 * scale), round(-y0 * scale)))


def pack(surface: pygame.Surface) -> None:
    """Have the empty parts of a finished picture skipped when it is drawn."""
    surface.set_alpha(255, pygame.RLEACCEL)


# -- the kit ---------------------------------------------------------------------


@dataclass(frozen=True)
class Spot:
    """A piece of the kit. `x` is measured from the middle of the window and `y`
    from its bottom edge, in design pixels, to the middle of the head or cymbal."""

    lane: str
    kind: str  # cymbal, hihat, rack, snare, floor or kick
    x: float
    y: float
    size: float
    lean: float  # degrees it is set up at
    lit: int  # which count of the count-in brings it on, 1 to 3


# From the back of the stage to the front: the order they are drawn in.
KIT: tuple[Spot, ...] = (
    Spot("crash_l", "cymbal", -468, 512, 252, -9, 1),
    Spot("ride", "cymbal", 468, 512, 268, 9, 1),
    Spot("hihat", "hihat", -548, 366, 156, -3, 2),
    Spot("kick", "kick", -372, 128, 118, 0, 3),
    Spot("kick", "kick", 372, 128, 118, 0, 3),
    Spot("tom_hi", "rack", -432, 322, 146, -7, 3),
    Spot("tom_mid", "rack", 440, 322, 158, 7, 3),
    Spot("snare", "snare", -540, 176, 160, 0, 2),
    Spot("tom_floor", "floor", 536, 208, 170, 0, 2),
)
FLOOR = 14  # the stage floor, above the window's bottom edge
REACH = 636  # how far the kit goes to each side of the middle
SWING = tuple(range(-14, 15, 2))  # degrees a struck cymbal is drawn at


def swing(age: float) -> float:
    """How far a cymbal struck `age` seconds ago leans, in degrees."""
    return 14 * math.exp(-3.2 * age) * math.cos(13 * age) if 0 <= age < 2 else 0.0


def dip(age: float) -> float:
    """How far down a drum struck `age` seconds ago is pushed, 0 to 1."""
    return math.exp(-13 * age) if 0 <= age < 0.6 else 0.0


@dataclass
class Piece:
    spot: Spot
    at: tuple[int, int]
    moving: list[Picture]  # one, or one for each step of SWING
    stand: Picture | None = None  # what stays still when it is struck
    glow: pygame.Surface | None = None  # its head in its lane's colour
    glow_at: tuple[int, int] = field(default=(0, 0))


class Kit:
    """The drums, for one window size."""

    def __init__(self, size: tuple[int, int], text: ui.Text) -> None:
        w, h = size
        self.px = text.px
        self.scale = text.scale
        inward = max(0.0, REACH - w / 2 / text.scale)  # a narrow window: closer together
        self.pieces = [self._make(spot, w, h, inward, text) for spot in KIT]
        for piece in self.pieces:
            for part in (*piece.moving, *([piece.stand] if piece.stand else [])):
                pack(part.face)
                pack(part.edge)

    def _make(self, spot: Spot, w: int, h: int, inward: float, text: ui.Text) -> Piece:
        s = self.scale
        side = -1 if spot.x < 0 else 1
        at = (round(w / 2 + (spot.x - side * inward) * s), h - round(spot.y * s))
        floor = spot.y - FLOOR
        d = spot.size
        if spot.kind in ("cymbal", "hihat"):
            return self._make_cymbal(spot, at, side, floor)
        stand = None
        flat = 0.0
        if spot.kind == "kick":
            body = kick_body(d, -side, floor)
            made = picture(body, (-d * 1.5, -d * 1.12, d * 1.5, floor + 6), s)
            self._mark(made, d, text)
            glow_size = (d * 2 * KICK_FACE, d * 2)
        elif spot.kind == "rack":
            flat, depth = 0.3, d * 0.6
            body = drum_body(d, depth, flat, 5) + _badge(depth * 0.62 + d * 0.15, 8)
            made = picture(body, (-d * 0.62, -d * 0.4, d * 0.62, depth + d * 0.32), s, spot.lean)
            arm = _tube((0, depth * 0.5), (-side * 6, d * 1.05), 12) + _collar(-side * 4, d * 0.92)
            stand = picture(arm, (-30, 0, 30, d * 1.1), s)
        elif spot.kind == "snare":
            flat, depth = 0.33, d * 0.36
            made = picture(drum_body(d, depth, flat, 7, chrome=True),
                           (-d * 0.6, -d * 0.24, d * 0.6, depth + d * 0.26), s)  # fmt: skip
            cup = depth + d * 0.16
            legs = ""
            for x in (-0.42, 0.42):  # the arms of its basket
                legs += _tube((0, cup + 26), (d * x, cup - 8), 6.5)
            legs += _tripod(0, cup + 24, floor, d * 0.42)
            stand = picture(legs, (-d * 0.55, 0, d * 0.55, floor + 6), s)
        else:
            flat, depth = 0.33, d * 0.74
            far, near = floor_legs(d, depth, floor)
            body = drum_body(d, depth, flat, 5) + _badge(depth * 0.6 + d * 0.16, 9) + near
            made = picture(body, (-d * 0.62, -d * 0.24, d * 0.62, floor + 7), s)
            stand = picture(far, (-d * 0.3, 0, d * 0.3, floor), s)
        if spot.kind != "kick":
            glow_size = (d - 10, d * flat - 9)
        glow, glow_at = self._glow(spot, glow_size)
        return Piece(spot, at, [made], stand, glow, glow_at)

    def _make_cymbal(self, spot: Spot, at: tuple[int, int], side: int, floor: float) -> Piece:
        s, w = self.scale, spot.size
        if spot.kind == "hihat":
            top = cymbal_body(w, 0.2) + cymbal_top(w * 0.055)
            low = cymbal_body(w, 0.2, under=True).replace("bow", "bow2").replace("edge", "edge2")
            body = f'<g transform="translate(0 13)">{low}</g>{top}'
            rod = _tube((0, -52), (0, floor * 0.5), 5) + _tube((0, 24), (0, floor * 0.72), 9)
            rod += _collar(0, floor * 0.36) + _tripod(0, floor * 0.72, floor, 38)
            stand = picture(rod, (-62, -58, 62, floor + 6), s)
        else:
            body = cymbal_body(w, 0.23) + cymbal_top(w * 0.058)
            joint = (side * 34, 118.0)  # a boom arm up from the stand to the cymbal
            rod = _tube((joint[0], joint[1]), (joint[0], floor * 0.72), 11)
            rod += _tube((side * 48, 158.0), (0, 4), 7.5) + _collar(*joint, 20, 20)
            rod += _collar(joint[0], floor * 0.52, 18, 16)
            rod += _tripod(joint[0], floor * 0.76, floor, 50)
            stand = picture(rod, (-110, -8, 110, floor + 6), s)
        reach = w * 0.53
        turns = [
            picture(body, (-reach, -w * 0.26, reach, w * 0.26), s, spot.lean + a) for a in SWING
        ]
        return Piece(spot, at, turns, stand)

    def _mark(self, made: Picture, r: float, text: ui.Text) -> None:
        """The game's initials on a bass drum's head, low enough to clear the logo."""
        side = text.px(r * 1.6)
        canvas = pygame.Surface((side, side), pygame.SRCALPHA)
        size = round(r * 0.86)
        middle = (side // 2, side // 2)
        first = text.width("D", size, True)
        both = first + text.width("F", size, True)
        x, y = middle[0] - both // 2, middle[1]
        ui.fancy(text, canvas, "D", size, (x, y - text.px(4)), ui.fill_from(art.ORANGE), "midleft")
        ui.fancy(text, canvas, "F", size, (x + first, y + text.px(5)), ui.GOLD_FILL, "midleft")
        turned = pygame.transform.rotozoom(canvas, 6, 1.0)
        made.face.blit(
            turned, turned.get_rect(center=(made.anchor[0], made.anchor[1] + text.px(r * 0.3)))
        )

    def _glow(
        self, spot: Spot, size: tuple[float, float]
    ) -> tuple[pygame.Surface, tuple[int, int]]:
        """The head lit in the lane's colour, shown for a moment when it is struck."""
        w, h = (max(2, round(v * self.scale)) for v in size)
        color = ui.LANE_COLORS[spot.lane]
        k = 0.84 if spot.kind == "kick" else 1.0
        w, h = round(w * k), round(h * k)
        defs = art.radial("g", 0, 0, 50, [(0, art.mix(color, art.WHITE, 0.5), 0.75),
                                          (1, color, 0.8)])  # fmt: skip
        body = (
            f'<g transform="translate({w / 2} {h / 2}) rotate({spot.lean}) '
            f'scale({w / 100:.4f} {h / 100:.4f})"><circle cx="0" cy="0" r="50" fill="url(#g)"/></g>'
        )
        return svg.rasterise(art.doc(w, h, body, defs), (w, h)), (
            -w // 2,
            -h // 2 + round(3 * self.scale),
        )

    def draw(self, screen: pygame.Surface, state) -> None:
        """The whole kit. `state(piece)` gives how long ago it was struck and how far
        from its place it is as (age, dx, dy), or None if it is not there yet."""
        shown = []
        for piece in self.pieces:
            now = state(piece)
            if now is None:
                continue
            age, dx, dy = now
            x, y = piece.at[0] + dx, piece.at[1] + dy
            if len(piece.moving) > 1:
                turn = swing(age) * (1 if piece.spot.x < 0 else -1)
                step = min(range(len(SWING)), key=lambda i: abs(SWING[i] - turn))
                shown.append((piece, piece.moving[step], (x, y), (x, y), age))
            else:
                push = self.px(4 if piece.spot.kind == "kick" else 8) * dip(age)
                shown.append((piece, piece.moving[0], (x, y + round(push)), (x, y), age))
        for layer in ("edge", "face"):
            for piece, _moving, _at, (x, y), _age in shown:
                if piece.spot.kind == "rack" and piece.stand is not None:  # behind the bass drums
                    arm = piece.stand
                    screen.blit(getattr(arm, layer), (x - arm.anchor[0], y - arm.anchor[1]))
            for piece, moving, at, still, age in shown:
                stand = None if piece.spot.kind == "rack" else piece.stand
                for part, (x, y) in ((stand, still), (moving, at)):
                    if part is not None:
                        where = (x - part.anchor[0], y - part.anchor[1])
                        screen.blit(getattr(part, layer), where)
                if layer == "face" and piece.glow is not None and dip(age) > 0.05:
                    piece.glow.set_alpha(
                        round((90 if piece.spot.kind == "kick" else 200) * dip(age))
                    )
                    screen.blit(piece.glow, (at[0] + piece.glow_at[0], at[1] + piece.glow_at[1]))
