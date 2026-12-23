"""The art kit: SVG templates for the pieces that come in many sizes or colours
(indigo panels, white cards, slanted buttons, cymbal medals, stars, key caps),
and blit helpers that rasterise each at the exact size drawn, once.

The style is screen-printed pop art: flat colour, hard edges, thin bright
lines and a contour-line motif, over the live-show backdrop in theme.py.

Fixed artwork (drum icons, the emblem) lives as plain SVG files in
drumgame/assets/svg/. Everything here is ordinary SVG text, so a template's
output can be saved and opened in any SVG editor (see `tools/` in the README).
All coordinates are screen pixels: a template is built for one size.

pygame's renderer only does gradients right with gradientUnits="userSpaceOnUse"
and absolute coordinates, and has no filters: glows are stacked translucent
strokes and radial gradients.
"""

from __future__ import annotations

import math
from functools import lru_cache

import pygame

from drumgame.game import svg

Color = tuple[int, int, int]
Point = tuple[float, float]

WHITE: Color = (255, 255, 255)
BLACK: Color = (0, 0, 0)

GOLD: Color = (255, 210, 0)
BLUE: Color = (20, 128, 255)
ORANGE: Color = (255, 84, 24)
RED: Color = (236, 22, 76)
GREEN: Color = (0, 178, 92)
PURPLE: Color = (168, 40, 232)
STEEL: Color = (104, 110, 168)
BUTTON_COLORS: dict[str, Color] = {
    "gold": GOLD,
    "blue": BLUE,
    "orange": ORANGE,
    "red": RED,
    "green": GREEN,
    "purple": PURPLE,
    "steel": STEEL,
}

FRAME = 8  # room between a panel's edge and its content, design pixels
INDIGO: Color = (46, 30, 206)  # the panels, top and bottom
INDIGO_DEEP: Color = (26, 14, 134)
EDGE: Color = (140, 150, 255)  # their thin bright outline
INK: Color = (20, 14, 92)  # lines and text on white


# -- colour helpers -------------------------------------------------------------


def clamp8(v: float) -> int:
    return max(0, min(255, round(v)))


def mix(a: Color, b: Color, t: float) -> Color:
    """Blend from `a` (t=0) to `b` (t=1)."""
    return (
        clamp8(a[0] + (b[0] - a[0]) * t),
        clamp8(a[1] + (b[1] - a[1]) * t),
        clamp8(a[2] + (b[2] - a[2]) * t),
    )


def shade(color: Color, k: float) -> Color:
    """Lighter toward white for k > 0, darker toward black for k < 0 (|k| <= 1)."""
    return mix(color, WHITE, k) if k >= 0 else mix(color, BLACK, -k)


def hexc(color: Color) -> str:
    """'#rrggbb' for an RGB tuple."""
    return "#{:02x}{:02x}{:02x}".format(*(clamp8(c) for c in color[:3]))


def luminance(color: Color) -> float:
    """Relative luminance (0 black to 1 white), as WCAG defines it."""

    def lin(c: int) -> float:
        v = c / 255
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4

    r, g, b = (lin(c) for c in color[:3])
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: Color, b: Color) -> float:
    """WCAG contrast ratio between two colours, 1 to 21."""
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


# -- SVG primitives -------------------------------------------------------------


def pts(points: list[Point]) -> str:
    return " ".join(f"{x:.2f},{y:.2f}" for x, y in points)


def stops(spec: list[tuple[float, Color, float]]) -> str:
    return "".join(
        f'<stop offset="{o:.3f}" stop-color="{hexc(c)}" stop-opacity="{a:.3f}"/>'
        for o, c, a in spec
    )


def linear(gid: str, x1: float, y1: float, x2: float, y2: float, spec) -> str:
    return (
        f'<linearGradient id="{gid}" gradientUnits="userSpaceOnUse" x1="{x1:.2f}" y1="{y1:.2f}"'
        f' x2="{x2:.2f}" y2="{y2:.2f}">{stops(spec)}</linearGradient>'
    )


def radial(gid: str, cx: float, cy: float, r: float, spec) -> str:
    return (
        f'<radialGradient id="{gid}" gradientUnits="userSpaceOnUse" cx="{cx:.2f}" cy="{cy:.2f}"'
        f' r="{max(r, 0.01):.2f}" fx="{cx:.2f}" fy="{cy:.2f}">{stops(spec)}</radialGradient>'
    )


def doc(w: float, h: float, body: str, defs: str = "") -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.0f}" height="{h:.0f}" '
        f'viewBox="0 0 {w:.2f} {h:.2f}"><defs>{defs}</defs>{body}</svg>'
    )


def poly(
    points: list[Point],
    fill: str = "none",
    stroke: str = "none",
    width: float = 0,
    opacity: float = 1.0,
    join: str = "miter",
) -> str:
    sw = f' stroke-width="{width:.2f}" stroke-linejoin="{join}"' if stroke != "none" else ""
    op = f' opacity="{opacity:.3f}"' if opacity < 1 else ""
    return f'<polygon points="{pts(points)}" fill="{fill}" stroke="{stroke}"{sw}{op}/>'


def chamfer(x0: float, y0: float, x1: float, y1: float, big: float, small: float) -> list[Point]:
    """A rectangle with its top-left and bottom-right corners cut by `big` and
    the other two by `small`: the steel-plate outline used across the kit."""
    return [
        (x0 + big, y0),
        (x1 - small, y0),
        (x1, y0 + small),
        (x1, y1 - big),
        (x1 - big, y1),
        (x0 + small, y1),
        (x0, y1 - small),
        (x0, y0 + big),
    ]


def blade(x0: float, y0: float, x1: float, y1: float, skew: float, cut: float) -> list[Point]:
    """A parallelogram leaning right (the top is `skew` further right) with its
    top-left and bottom-right corners cut: the glossy button outline."""
    h = max(1e-6, y1 - y0)
    k = skew / h
    return [
        (x0 + skew + cut, y0),
        (x1, y0),
        (x1 - k * (h - cut), y1 - cut),
        (x1 - skew - cut, y1),
        (x0, y1),
        (x0 + k * (h - cut), y0 + cut),
    ]


def inset_points(points: list[Point], d: float) -> list[Point]:
    """`points` (a convex polygon, clockwise on screen) moved `d` inward along
    each corner's bisector: close enough to a true offset for these shapes."""
    n = len(points)
    cx = sum(p[0] for p in points) / n
    cy = sum(p[1] for p in points) / n
    out = []
    for i, (x, y) in enumerate(points):
        px_, py_ = points[i - 1]
        nx_, ny_ = points[(i + 1) % n]
        # unit normals of the two edges, pointing inward (toward the centroid)
        normals = []
        for ax, ay, bx, by in ((px_, py_, x, y), (x, y, nx_, ny_)):
            ex, ey = bx - ax, by - ay
            length = max(1e-9, (ex * ex + ey * ey) ** 0.5)
            nx, ny = -ey / length, ex / length
            mx, my = (ax + bx) / 2, (ay + by) / 2
            if (cx - mx) * nx + (cy - my) * ny < 0:
                nx, ny = -nx, -ny
            normals.append((nx, ny))
        sx, sy = normals[0][0] + normals[1][0], normals[0][1] + normals[1][1]
        dot = max(0.3, (sx * normals[0][0] + sy * normals[0][1]))
        out.append((x + sx * d / dot, y + sy * d / dot))
    return out


def ink_on(color: Color) -> Color:
    """White or dark ink, whichever reads better on `color`."""
    return WHITE if contrast(WHITE, color) >= 2.4 else INK


# -- templates ------------------------------------------------------------------


def contour_lines(w: float, h: float, lw: float, color: Color, opacity: float) -> str:
    """The kit's motif: a few nested curves in the bottom-right corner, like the
    lines of a poster carried on over a flat surface."""
    out = ""
    reach = min(w, h * 2.4)
    for i in range(4):
        d = reach * (0.86 - 0.19 * i)
        x0, y1 = w - d, h - d * h / reach
        out += (
            f'<path d="M {x0:.1f} {h - lw:.1f} C {x0 + d * 0.45:.1f} {h - lw:.1f} '
            f"{x0 + d * 0.3:.1f} {y1 + h * 0.08:.1f} {w - lw:.1f} {y1:.1f}" + '"/>'
        )
    return (
        f'<g fill="none" stroke="{hexc(color)}" stroke-width="{lw * 2.2:.2f}" '
        f'opacity="{opacity:.3f}">{out}</g>'
    )


def panel_svg(w: int, h: int, s: float = 1.0, cut: float = 14, accent: Color | None = None) -> str:
    """An indigo panel for white text: a cut top-left corner, contour lines, a
    thin bright edge and, with `accent`, a solid stripe along the top."""
    lw, c = max(1.0, 1.6 * s), max(3.0, cut * s)
    e = lw / 2
    outer: list[Point] = [(e + c, e), (w - e, e), (w - e, h - e), (e, h - e), (e, e + c)]
    defs = linear("p", 0, 0, 0, h, [(0, INDIGO, 1), (1, INDIGO_DEEP, 1)])
    body = poly(outer, "url(#p)")
    body += contour_lines(w, h, lw, (104, 88, 255), 0.28)
    if accent is not None:
        t = max(3.0, 6 * s)
        body += poly([(e + c, e), (w - e, e), (w - e, e + t), (e + c - t, e + t)], hexc(accent))
    body += poly(outer, "none", hexc(EDGE), lw)
    # a white tick in the cut corner
    k = c * 0.62
    body += poly([(0, 0), (k, 0), (0, k)], "#ffffff")
    return doc(w, h, body, defs)


def plate_svg(
    w: int,
    h: int,
    s: float = 1.0,
    edge: Color = EDGE,
    alpha: float = 0.94,
    cut: float = 8,
    lit: float = 0.0,
) -> str:
    """A small near-black plate with a coloured edge, for fields and notices
    (search box, messages, the F3 overlay)."""
    lw = max(1.0, 1.6 * s) * (1 + 0.6 * lit)
    c, e = max(2.0, cut * s), lw / 2
    outer: list[Point] = [(e + c, e), (w - e, e), (w - e, h - e - c), (w - e - c, h - e),
                          (e, h - e), (e, e + c)]  # fmt: skip
    defs = linear("g", 0, 0, 0, h, [(0, (20, 14, 78), alpha), (1, (8, 6, 40), alpha)])
    return doc(w, h, poly(outer, "url(#g)", hexc(edge), lw), defs)


def card_svg(w: int, h: int, s: float = 1.0, lit: bool = False, pad: int = 0) -> str:
    """A white card for dark text: a song, a setting. When `lit`, a thick orange
    frame with a yellow rim outside it, in a margin of `pad` pixels."""
    W, H = w + 2 * pad, h + 2 * pad
    lw = max(1.0, 1.4 * s)
    r = max(2.0, 5 * s)

    def box(d: float, fill: str, extra: str = "") -> str:
        return (
            f'<rect x="{pad - d:.2f}" y="{pad - d:.2f}" width="{w + 2 * d:.2f}" '
            f'height="{h + 2 * d:.2f}" rx="{r + max(0.0, d):.2f}" fill="{fill}" {extra}/>'
        )

    defs = linear(
        "w", 0, pad, 0, pad + h, [(0, WHITE, 1), (0.6, WHITE, 1), (1, (218, 226, 252), 1)]
    )
    body = ""
    if lit and pad:
        body += box(pad * 0.95, "#ffd200") + box(pad * 0.55, "#ff5418")
        body += box(0, "url(#w)")
    else:
        body += box(-lw / 2, "url(#w)", f'stroke="#2a1ea8" stroke-width="{lw:.2f}"')
    # contour lines at the right end, very faint
    lines = "".join(
        f'<path d="M {pad + w - h * (1.9 - i * 0.42):.1f} {pad + h - lw:.1f} '
        f"C {pad + w - h * (1.0 - i * 0.3):.1f} {pad + h - lw:.1f} "
        f"{pad + w - h * (1.2 - i * 0.3):.1f} {pad + h * 0.3:.1f} "
        f"{pad + w - h * (0.5 - i * 0.12):.1f} {pad + lw:.1f}" + '"/>'
        for i in range(3)
    )
    body += f'<g fill="none" stroke="#5a50e8" stroke-width="{lw:.2f}" opacity="0.2">{lines}</g>'
    return doc(W, H, body, defs)


def button_svg(
    w: int,
    h: int,
    color: Color,
    s: float = 1.0,
    lit: bool = False,
    pad: int = 0,
    skew: float = 18,
) -> str:
    """A slanted block of flat colour with a deeper foot and a white edge. When
    `lit`, a solid yellow and white offset frame stands out round it, in a
    margin of `pad` pixels."""
    W, H = w + 2 * pad, h + 2 * pad
    sk, lw = skew * s, max(1.0, 1.8 * s)
    x0, y0, x1, y1 = pad, pad, pad + w, pad + h

    def slab(d: float) -> list[Point]:
        return [(x0 + sk - d, y0 - d), (x1 + d, y0 - d), (x1 - sk + d, y1 + d), (x0 - d, y1 + d)]

    body = ""
    if lit and pad:
        body += poly(slab(pad * 0.9), hexc(INK)) + poly(slab(pad * 0.62), "#ffffff")
    body += poly(slab(0), hexc(color))
    k = 0.62  # where the deeper foot starts
    foot = [(x0 + sk * (1 - k), y0 + h * k), (x1 - sk * k, y0 + h * k), (x1 - sk, y1), (x0, y1)]
    body += poly(foot, "#dfe6ff" if color == WHITE else hexc(shade(color, -0.14)))
    # a white slash near the right end
    a, b = x1 - sk - h * 0.42, h * 0.16
    if w > 2 * h:
        slash: list[Point] = [(a + sk, y0), (a + sk + b, y0), (a + b, y1), (a, y1)]
        body += poly(slash, "#5a50e8" if color == WHITE else "#ffffff", opacity=0.2)
    inner = [(x0 + sk + lw, y0 + lw / 2), (x1 - lw, y0 + lw / 2), (x1 - sk - lw, y1 - lw / 2),
             (x0 + lw, y1 - lw / 2)]  # fmt: skip
    body += poly(inner, "none", "#ffffff", lw, 1.0 if lit else 0.55)
    return doc(W, H, body)


def medal_svg(d: int, color: Color = GOLD, s: float = 1.0) -> str:
    """The grade medal is a cymbal seen from above: a disc in the medal's
    colour with lathe grooves, two light sweeps and a dark middle for the letter."""
    r = d / 2
    lw = max(1.0, 1.4 * s)
    body = f'<circle cx="{r}" cy="{r}" r="{r - lw:.2f}" fill="{hexc(INK)}"/>'
    body += f'<circle cx="{r}" cy="{r}" r="{r * 0.93:.2f}" fill="{hexc(color)}"/>'
    for a in (-0.9, 2.24):  # light sweeping across the metal
        p = [(r + r * 0.92 * math.cos(a + k), r + r * 0.92 * math.sin(a + k)) for k in
             (-0.34, -0.17, 0.0, 0.17, 0.34)]  # fmt: skip
        body += poly([(r, r), *p], hexc(shade(color, 0.6)), opacity=0.75)
    for k in (0.86, 0.78, 0.7):
        body += (
            f'<circle cx="{r}" cy="{r}" r="{r * k:.2f}" fill="none" '
            f'stroke="{hexc(shade(color, -0.35))}" stroke-width="{lw * 0.8:.2f}" opacity="0.7"/>'
        )
    body += (
        f'<circle cx="{r}" cy="{r}" r="{r * 0.6:.2f}" fill="{hexc(INDIGO_DEEP)}" stroke="#ffffff" '
        f'stroke-width="{lw * 1.4:.2f}"/>'
    )
    return doc(d, d, body)


def badge_svg(w: int, h: int, color: Color = GOLD, s: float = 1.0) -> str:
    """A small slanted flag, such as CLEAR on a song."""
    k = h * 0.3
    return doc(w, h, poly([(k, 0), (w, 0), (w - k, h), (0, h)], hexc(color)))


def star_svg(d: int, lit: bool, s: float = 1.0) -> str:
    """A five-point star: yellow when lit, dark when not."""
    r = d / 2
    star = []
    for i in range(10):
        a = -math.pi / 2 + i * math.pi / 5
        rr = r * (0.96 if i % 2 == 0 else 0.42)
        star.append((r + rr * math.cos(a), r * 1.04 + rr * math.sin(a)))
    lw = max(0.8, 0.9 * s)
    if lit:
        return doc(d, d, poly(star, hexc(GOLD), hexc(shade(ORANGE, -0.2)), lw, join="round"))
    return doc(d, d, poly(star, "#170c60", "#5a50c8", lw, join="round"))


def keycap_svg(w: int, h: int, s: float = 1.0) -> str:
    """A small white key cap with a deeper lip."""
    r, lip = max(2.0, 4 * s), max(1.5, 3 * s)
    return doc(
        w,
        h,
        f'<rect x="0" y="0" width="{w}" height="{h}" rx="{r:.2f}" fill="#9aa2ea"/>'
        f'<rect x="0" y="0" width="{w}" height="{h - lip:.2f}" rx="{r:.2f}" fill="#ffffff"/>',
    )


def glow_svg(d: int, color: Color, strength: float = 1.0) -> str:
    """A soft round glow, bright in the middle and fading out."""
    r = d / 2
    defs = radial(
        "g",
        r,
        r,
        r,
        [(0, shade(color, 0.6), 0.9 * strength), (0.25, color, 0.55 * strength), (1, color, 0)],
    )
    return doc(d, d, f'<circle cx="{r:.2f}" cy="{r:.2f}" r="{r:.2f}" fill="url(#g)"/>', defs)


# -- blit helpers ---------------------------------------------------------------
# Each is cached on its parameters, so a frame only blits.


def _q(s: float) -> float:
    return round(s, 3)


@lru_cache(maxsize=256)
def panel_surface(
    w: int, h: int, s: float, cut: float = 14, accent: Color | None = None
) -> pygame.Surface:
    return svg.render(panel_svg(w, h, s, cut, accent), (w, h))


def panel(
    target: pygame.Surface,
    rect: pygame.Rect,
    s: float,
    frame: float = FRAME,
    cut: float = 14,
    accent: Color | None = None,
) -> pygame.Rect:
    """An indigo panel filling `rect`. Returns the rect for its content, `frame`
    design pixels inside the edge."""
    target.blit(panel_surface(rect.w, rect.h, _q(s), cut, accent), rect)
    return inset_of(rect, s, frame)


def inset_of(rect: pygame.Rect, s: float, frame: float = FRAME) -> pygame.Rect:
    """The content area of a panel filling `rect`."""
    f = round(max(3.0, frame * s)) + 2
    return rect.inflate(-2 * f, -2 * f)


@lru_cache(maxsize=256)
def plate_surface(
    w: int,
    h: int,
    s: float,
    edge: Color = EDGE,
    alpha: float = 0.94,
    cut: float = 8,
    lit: float = 0.0,
) -> pygame.Surface:
    return svg.render(plate_svg(w, h, s, edge, alpha, cut, lit), (w, h))


def plate(target: pygame.Surface, rect: pygame.Rect, s: float, **kw) -> None:
    target.blit(plate_surface(rect.w, rect.h, _q(s), **kw), rect)


def card_pad(s: float) -> int:
    """How far a chosen card's frame stands out round it."""
    return max(3, round(6 * s))


@lru_cache(maxsize=128)
def card_surface(w: int, h: int, s: float, lit: bool, pad: int) -> pygame.Surface:
    return svg.render(card_svg(w, h, s, lit, pad), (w + 2 * pad, h + 2 * pad))


def card(target: pygame.Surface, rect: pygame.Rect, s: float, lit: bool = False) -> None:
    """A white card filling `rect`; when `lit` its frame stands a little outside."""
    pad = card_pad(s) if lit else 0
    target.blit(card_surface(rect.w, rect.h, _q(s), lit, pad), (rect.x - pad, rect.y - pad))


def well(target: pygame.Surface, rect: pygame.Rect, s: float) -> None:
    """The black box a big number sits in."""
    pygame.draw.rect(target, (6, 6, 16), rect, border_radius=max(2, round(5 * s)))


def button_pad(rect: pygame.Rect, s: float) -> int:
    """The margin a chosen button's frame needs round it."""
    return max(4, round(min(rect.h * 0.2, 9 * s)))


@lru_cache(maxsize=256)
def button_surface(
    w: int, h: int, color: Color, s: float, lit: bool, pad: int, skew: float = 18
) -> pygame.Surface:
    return svg.render(button_svg(w, h, color, s, lit, pad, skew), (w + 2 * pad, h + 2 * pad))


def button(
    target: pygame.Surface,
    rect: pygame.Rect,
    color: Color,
    s: float,
    lit: bool = False,
    skew: float = 18,
) -> None:
    """A slanted button filling `rect`; chosen, its frame stands a little outside."""
    pad = button_pad(rect, s)
    surf = button_surface(rect.w, rect.h, color, _q(s), lit, pad, skew)
    target.blit(surf, (rect.x - pad, rect.y - pad))


@lru_cache(maxsize=128)
def medal_surface(d: int, color: Color, s: float) -> pygame.Surface:
    return svg.render(medal_svg(d, color, s), (d, d))


@lru_cache(maxsize=64)
def badge_surface(w: int, h: int, color: Color, s: float) -> pygame.Surface:
    return svg.render(badge_svg(w, h, color, s), (w, h))


@lru_cache(maxsize=64)
def star_surface(d: int, lit: bool, s: float) -> pygame.Surface:
    return svg.render(star_svg(d, lit, s), (d, d))


@lru_cache(maxsize=128)
def keycap_surface(w: int, h: int, s: float) -> pygame.Surface:
    return svg.render(keycap_svg(w, h, s), (w, h))


@lru_cache(maxsize=128)
def glow_surface(d: int, color: Color, strength: float = 1.0) -> pygame.Surface:
    return svg.render(glow_svg(d, color, strength), (d, d))


@lru_cache(maxsize=256)
def icon_surface(name: str, w: int, h: int, color: Color) -> pygame.Surface:
    """An icon file from the assets, its key colours (#ff00ff base, #ff80ff light,
    #800080 dark) swapped for shades of `color`."""
    return svg.load(name, (w, h), icon_colors(color))


def icon_colors(color: Color) -> dict[str, str]:
    return {
        "#ff00ff": hexc(color),
        "#ff80ff": hexc(shade(color, 0.55)),
        "#800080": hexc(shade(color, -0.55)),
    }


def clear_caches() -> None:
    for fn in (
        panel_surface,
        plate_surface,
        button_surface,
        medal_surface,
        badge_surface,
        star_surface,
        card_surface,
        keycap_surface,
        glow_surface,
        icon_surface,
        asset_surface,
        mascot_surface,
        mascot_poster,
        stick_surface,
    ):
        fn.cache_clear()


@lru_cache(maxsize=64)
def asset_surface(name: str, w: int, h: int) -> pygame.Surface:
    """An asset file drawn as it is, at `w` x `h`."""
    return svg.load(name, (w, h))


MASCOT_NAMES = ("mascot.png", "mascot.webp", "mascot.jpg")
_mascot_source: list[pygame.Surface | None] = []


def mascot_source() -> pygame.Surface | None:
    """The picture on the main menu: a `mascot.png` (or .webp, .jpg) in the
    player's config folder if there is one, else the bundled artwork. Use a
    picture with a transparent background so it sits on the stage. None if
    nothing could be loaded."""
    if _mascot_source:
        return _mascot_source[0]
    from importlib import resources

    from drumgame.config import user_config_path

    found: pygame.Surface | None = None
    candidates: list = [user_config_path().parent / name for name in MASCOT_NAMES]
    candidates.append(resources.files("drumgame").joinpath("assets", "mascot.webp"))
    for path in candidates:
        try:
            if path.is_file():
                found = pygame.image.load(str(path))
                if pygame.display.get_surface() is not None:
                    found = found.convert_alpha()
                break
        except (pygame.error, OSError):
            continue
    _mascot_source.append(found)
    return found


@lru_cache(maxsize=16)
def mascot_surface(w: int, h: int) -> pygame.Surface | None:
    """The mascot scaled to fit inside `w` x `h`, keeping its shape."""
    src = mascot_source()
    if src is None:
        return None
    sw, sh = src.get_size()
    k = min(w / sw, h / sh)
    return pygame.transform.smoothscale(src, (max(1, round(sw * k)), max(1, round(sh * k))))


@lru_cache(maxsize=16)
def mascot_poster(w: int, h: int, s: float, skew: float = 40) -> pygame.Surface | None:
    """The mascot stepping out of a slanted poster, `w` x `h` in all: the slab
    stops short of the top, so the head and the sticks stand clear of it."""
    picture = mascot_surface(w, h) if w >= 40 and h >= 40 else None
    if picture is None:
        return None
    out = pygame.Surface((w, h), pygame.SRCALPHA)
    off, sk = max(3, round(10 * s)), min(skew * s, w / 4)
    top = h - picture.get_height() * 0.72
    slab: list[Point] = [(sk, top), (w - off, top), (w - off - sk, h - off), (0, h - off)]
    body = poly([(x + off, y + off) for x, y in slab], hexc(GOLD))
    body += poly(slab, hexc(ORANGE), "#ffffff", max(2.0, 4 * s))
    out.blit(svg.render(doc(w, h, body), (w, h)), (0, 0))
    out.blit(picture, picture.get_rect(midbottom=(w // 2, h - off)))
    return out


STICK_BOX = 126  # the drumstick's picture is drawn in a square this size
STICK_TIP = (9.0, 9.0)  # where in it the end of the tip is


def stick_svg(angle: float) -> str:
    """A drumstick lying at `angle` degrees below level, its tip at STICK_TIP:
    an oval bead, a thin neck widening over the shoulder, a round butt end."""
    shaft = (
        "M13,-2 C28,-2.4 42,-5.2 60,-5.2 L123,-5.2 Q129,-5.2 129,0 Q129,5.2 123,5.2 "
        "L60,5.2 C42,5.2 28,2.4 13,2 Z"
    )
    bead = 'cx="8" cy="0" rx="8.6" ry="5.4"'

    def layer(fill: str, stroke: str, width: float) -> str:
        paint = f'fill="{fill}" stroke="{stroke}" stroke-width="{width}" stroke-linejoin="round"'
        return f'<path d="{shaft}" {paint}/><ellipse {bead} {paint}/>'

    x, y = STICK_TIP
    body = (
        '<defs><linearGradient id="wood" gradientUnits="userSpaceOnUse" x1="0" y1="-7" x2="0" '
        'y2="7"><stop offset="0" stop-color="#ffe9b8"/><stop offset="0.45" stop-color="#f0c078"/>'
        '<stop offset="1" stop-color="#b9762f"/></linearGradient></defs>'
        f'<g transform="translate({x} {y}) rotate({angle})">'
        + layer("#ffffff", "#ffffff", 7.0)
        + layer(hexc(INK), hexc(INK), 3.2)
        + layer("url(#wood)", "none", 0.0)
        + '<line x1="54" y1="-2.8" x2="92" y2="-2.8" stroke="#fff6dc" stroke-width="1.5" '
        'stroke-linecap="round"/>'
        '<ellipse cx="6" cy="-1.8" rx="3.4" ry="1.5" fill="#fff6dc"/>'
        f'<path d="M100,-5.2 L104,-5.2 L104,5.2 L100,5.2 Z" fill="{hexc(ORANGE)}"/>'
        f'<path d="M107,-5.2 L109,-5.2 L109,5.2 L107,5.2 Z" fill="{hexc(ORANGE)}"/>'
        "</g>"
    )
    return doc(STICK_BOX, STICK_BOX, body)


@lru_cache(maxsize=16)
def stick_surface(side: int, angle: float) -> pygame.Surface:
    return svg.render(stick_svg(angle), (side, side)).copy()
