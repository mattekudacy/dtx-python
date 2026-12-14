"""The art kit: SVG templates for the pieces that come in many sizes or colours
(steel panels, glossy buttons, medals, stars, level tiles, key caps), and blit
helpers that rasterise each at the exact size drawn, once.

Fixed artwork (drum icons, the crowd, the truss) lives as plain SVG files in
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

# Glossy button colours, as on the arcade references.
GOLD: Color = (255, 190, 40)
BLUE: Color = (40, 140, 255)
ORANGE: Color = (255, 120, 30)
RED: Color = (235, 45, 60)
GREEN: Color = (50, 200, 80)
PURPLE: Color = (170, 70, 245)
STEEL: Color = (120, 130, 148)
BUTTON_COLORS: dict[str, Color] = {
    "gold": GOLD,
    "blue": BLUE,
    "orange": ORANGE,
    "red": RED,
    "green": GREEN,
    "purple": PURPLE,
    "steel": STEEL,
}

FRAME = 13  # steel panel frame width, design pixels
INSET: Color = (9, 13, 26)  # the dark glass that text sits on
INSET_EDGE: Color = (70, 110, 170)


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


def steel_stops(light: float = 0.0) -> list[tuple[float, Color, float]]:
    """Brushed steel along a diagonal: bands of light and dark."""
    base = [
        (0.00, (226, 231, 238)),
        (0.18, (150, 158, 170)),
        (0.34, (205, 211, 220)),
        (0.52, (118, 126, 139)),
        (0.70, (178, 185, 196)),
        (1.00, (104, 112, 125)),
    ]
    return [(o, shade(c, light), 1.0) for o, c in base]


def rivet(cx: float, cy: float, r: float, gid: str) -> tuple[str, str]:
    """A domed rivet: (defs, body)."""
    defs = radial(
        gid,
        cx - r * 0.35,
        cy - r * 0.35,
        r * 1.6,
        [(0, (255, 255, 255), 1), (0.35, (190, 196, 206), 1), (1, (70, 76, 88), 1)],
    )
    body = (
        f'<circle cx="{cx:.2f}" cy="{cy + r * 0.25:.2f}" r="{r:.2f}" fill="#000" opacity="0.45"/>'
        f'<circle cx="{cx:.2f}" cy="{cy:.2f}" r="{r:.2f}" fill="url(#{gid})" stroke="#2a2e38" '
        f'stroke-width="{max(0.6, r * 0.18):.2f}"/>'
    )
    return defs, body


# -- templates ------------------------------------------------------------------


def steel_panel_svg(
    w: int,
    h: int,
    s: float = 1.0,
    frame: float = FRAME,
    cut: float = 18,
    accent: Color | None = None,
    inset_alpha: float = 0.9,
    rivets: bool = True,
) -> str:
    """A brushed-steel frame with chamfered corners, rivets and a dark glass
    inset for text. `frame`, `cut` are design pixels; `s` scales them."""
    f, c, lw = max(3.0, frame * s), max(4.0, cut * s), max(1.0, 1.4 * s)
    outer = chamfer(0.5, 0.5, w - 0.5, h - 0.5, c, c * 0.45)
    inner = inset_points(outer, f)
    defs = linear("steel", 0, 0, w * 0.6 + h * 0.4, h, steel_stops())
    defs += linear(
        "glass",
        0,
        0,
        0,
        h,
        [(0, (20, 28, 50), inset_alpha), (0.5, INSET, inset_alpha), (1, (6, 9, 20), inset_alpha)],
    )
    body = poly(outer, "url(#steel)", "#15181f", lw)
    # bevel: a bright line just inside the top-left edges, a dark one bottom-right
    bev = inset_points(outer, lw * 1.2)
    body += (
        f'<polyline points="{pts([bev[6], bev[7], bev[0], bev[1]])}" fill="none" '
        f'stroke="#ffffff" stroke-width="{lw:.2f}" opacity="0.75"/>'
    )
    body += (
        f'<polyline points="{pts([bev[2], bev[3], bev[4], bev[5]])}" fill="none" '
        f'stroke="#3a404c" stroke-width="{lw:.2f}" opacity="0.8"/>'
    )
    # a groove running round the middle of the frame
    body += poly(inset_points(outer, f * 0.42), "none", "#4a515e", lw * 0.9, 0.7)
    body += poly(inset_points(outer, f * 0.42 + lw), "none", "#f4f7fb", lw * 0.7, 0.45)
    # the inset: a dark rim (the frame's inner wall) and the glass
    body += poly(inset_points(outer, f - lw * 1.5), "#1b1f29", "#59606e", lw * 0.8)
    body += poly(inner, "url(#glass)", "#03050a", lw * 1.2)
    glass_hi = inset_points(inner, lw * 1.4)
    body += (
        f'<polyline points="{pts([glass_hi[7], glass_hi[0], glass_hi[1]])}" fill="none" '
        f'stroke="{hexc(INSET_EDGE)}" stroke-width="{lw * 0.8:.2f}" opacity="0.55"/>'
    )
    if accent is not None:
        a0, a1 = inner[0], inner[1]
        y = a0[1] + lw * 1.8
        for width, op in ((lw * 5, 0.18), (lw * 2.6, 0.35), (lw * 1.3, 1.0)):
            body += (
                f'<line x1="{a0[0] + lw * 2:.2f}" y1="{y:.2f}" x2="{a1[0] - lw * 2:.2f}" '
                f'y2="{y:.2f}" stroke="{hexc(accent)}" stroke-width="{width:.2f}" '
                f'stroke-linecap="round" opacity="{op}"/>'
            )
    if rivets and w > 6 * f and h > 4 * f:
        r = max(1.6, f * 0.22)
        spots = [
            (c * 0.55 + f * 0.9, f * 0.5),
            (w - f * 0.5, c * 0.45 + f * 0.6),
            (f * 0.5, h - c * 0.45 - f * 0.6),
            (w - c * 0.55 - f * 0.9, h - f * 0.5),
        ]
        if w > 30 * f:
            spots += [(w / 2, f * 0.5), (w / 2, h - f * 0.5)]
        for i, (x, y) in enumerate(spots):
            d, b = rivet(x, y, r, f"rv{i}")
            defs += d
            body += b
    return doc(w, h, body, defs)


def plate_svg(
    w: int,
    h: int,
    s: float = 1.0,
    edge: Color = INSET_EDGE,
    alpha: float = 0.88,
    cut: float = 10,
    lit: float = 0.0,
) -> str:
    """A small dark glass plate with a thin steel edge, for fields and tiles that
    sit inside panels or on the stage (search box, timing tiles)."""
    lw = max(1.0, 1.5 * s)
    c = max(2.0, cut * s)
    outer = chamfer(lw, lw, w - lw, h - lw, c, c * 0.5)
    defs = linear("g", 0, 0, 0, h, [(0, (24, 32, 56), alpha), (1, (6, 9, 20), alpha)])
    defs += linear("e", 0, 0, w, h, steel_stops(-0.1))
    body = ""
    if lit > 0:
        for width, op in ((lw * 6, 0.12), (lw * 3.5, 0.22)):
            body += poly(outer, "none", hexc(edge), width, op * lit, "round")
    body += poly(outer, "url(#g)", "url(#e)", lw * 1.6)
    hi = inset_points(outer, lw * 1.6)
    body += (
        f'<polyline points="{pts([hi[7], hi[0], hi[1]])}" fill="none" stroke="{hexc(edge)}"'
        f' stroke-width="{lw:.2f}" opacity="{0.45 + 0.5 * lit:.2f}"/>'
    )
    return doc(w, h, body, defs)


def button_svg(
    w: int,
    h: int,
    color: Color,
    s: float = 1.0,
    lit: bool = False,
    pad: int = 0,
    skew: float = 18,
    cut: float = 12,
    rim: float = 4,
) -> str:
    """A glossy arcade button: steel rim, a saturated gradient body with a glass
    highlight over its top half, and when `lit` a glow in its colour. The
    shape fills `w` x `h` inside a margin of `pad` pixels kept for the glow."""
    W, H = w + 2 * pad, h + 2 * pad
    sk, ct, rm = skew * s, cut * s, max(2.0, rim * s)
    lw = max(1.0, 1.2 * s)
    x0, y0, x1, y1 = pad, pad, pad + w, pad + h
    outer = blade(x0, y0, x1, y1, sk, ct)
    body_pts = inset_points(outer, rm)
    vivid = color if lit else mix(color, (60, 66, 84), 0.3)
    defs = linear("rim", x0, y0, x1 * 0.5 + x0 * 0.5, y1, steel_stops(0.05 if lit else -0.1))
    defs += linear(
        "body",
        0,
        y0 + rm,
        0,
        y1 - rm,
        [
            (0.00, shade(vivid, 0.55), 1),
            (0.46, shade(vivid, 0.08), 1),
            (0.50, shade(vivid, -0.22), 1),
            (0.85, shade(vivid, -0.42), 1),
            (1.00, shade(vivid, -0.05), 1),
        ],
    )
    gy1 = y0 + rm + (h - 2 * rm) * 0.48
    defs += linear(
        "gloss", 0, y0 + rm, 0, gy1, [(0, WHITE, 0.55 if lit else 0.3), (1, WHITE, 0.04)]
    )
    out = ""
    if lit and pad:
        glow = shade(color, 0.25)
        for width, op in (
            (pad * 1.9, 0.06),
            (pad * 1.35, 0.1),
            (pad * 0.85, 0.18),
            (pad * 0.4, 0.3),
        ):
            out += poly(outer, "none", hexc(glow), width, op, "round")
    out += poly(outer, "url(#rim)", "#14161c", lw)
    out += poly(body_pts, "url(#body)", hexc(shade(vivid, -0.6)), lw)
    # the glass highlight: the top half of the body, inset a little
    g = inset_points(body_pts, rm * 0.5)
    top = [(x, min(y, gy1)) for x, y in g]
    out += poly(top, "url(#gloss)")
    # diagonal hatching, faint, like the reference buttons' texture
    step = max(6.0, 9 * s)
    x: float = x0 - h
    lines = []
    while x < x1:
        lines.append(
            f'<line x1="{x:.1f}" y1="{y1 - rm:.1f}" x2="{x + h * 0.6:.1f}" y2="{y0 + rm:.1f}"/>'
        )
        x += step
    out += f'<g stroke="#ffffff" stroke-width="{lw * 0.7:.2f}" opacity="0.045">{"".join(lines)}</g>'
    hi = inset_points(body_pts, lw)
    out += (
        f'<polyline points="{pts([hi[5], hi[0], hi[1]])}" fill="none" '
        f'stroke="{hexc(shade(vivid, 0.75))}" stroke-width="{lw * 1.3:.2f}" opacity="0.9"/>'
    )
    return doc(W, H, out, defs)


def medal_svg(d: int, color: Color = GOLD, s: float = 1.0) -> str:
    """A round medal: a scalloped rim, a domed coin and an inner ring. The
    letter or word goes on top as text."""
    r = d / 2
    teeth = 28
    edge = []
    for i in range(teeth * 2):
        a = math.pi * i / teeth
        rr = r * (0.995 if i % 2 == 0 else 0.93)
        edge.append((r + rr * math.cos(a), r + rr * math.sin(a)))
    defs = radial(
        "coin",
        r * 0.7,
        r * 0.6,
        r * 1.2,
        [(0, shade(color, 0.75), 1), (0.45, shade(color, 0.15), 1), (1, shade(color, -0.45), 1)],
    )
    defs += linear(
        "rim",
        0,
        0,
        d,
        d,
        [(0, shade(color, 0.5), 1), (0.5, shade(color, -0.35), 1), (1, shade(color, 0.2), 1)],
    )
    lw = max(1.0, 1.4 * s)
    body = poly(edge, "url(#rim)", hexc(shade(color, -0.7)), lw)
    body += (
        f'<circle cx="{r:.2f}" cy="{r:.2f}" r="{r * 0.8:.2f}" fill="url(#coin)" '
        f'stroke="{hexc(shade(color, -0.55))}" stroke-width="{lw * 1.4:.2f}"/>'
    )
    body += (
        f'<circle cx="{r:.2f}" cy="{r:.2f}" r="{r * 0.68:.2f}" fill="none" '
        f'stroke="{hexc(shade(color, 0.6))}" stroke-width="{lw:.2f}" opacity="0.8"/>'
    )
    body += (
        f'<ellipse cx="{r * 0.82:.2f}" cy="{r * 0.55:.2f}" rx="{r * 0.42:.2f}" '
        f'ry="{r * 0.2:.2f}" fill="#ffffff" opacity="0.35"/>'
    )
    return doc(d, d, body, defs)


def badge_svg(w: int, h: int, color: Color = GOLD, s: float = 1.0) -> str:
    """An oval coin badge, such as CLEAR on a song card."""
    rx, ry = w / 2, h / 2
    lw = max(1.0, 1.3 * s)
    defs = radial(
        "coin",
        rx * 0.75,
        ry * 0.5,
        max(rx, ry) * 1.2,
        [(0, shade(color, 0.7), 1), (0.5, shade(color, 0.1), 1), (1, shade(color, -0.45), 1)],
    )
    defs += linear(
        "rim",
        0,
        0,
        w,
        h,
        [(0, shade(color, 0.55), 1), (0.5, shade(color, -0.4), 1), (1, shade(color, 0.25), 1)],
    )
    body = (
        f'<ellipse cx="{rx:.2f}" cy="{ry:.2f}" rx="{rx - lw:.2f}" ry="{ry - lw:.2f}" '
        f'fill="url(#rim)" stroke="{hexc(shade(color, -0.7))}" stroke-width="{lw:.2f}"/>'
    )
    body += (
        f'<ellipse cx="{rx:.2f}" cy="{ry:.2f}" rx="{rx * 0.86:.2f}" ry="{ry * 0.76:.2f}" '
        f'fill="url(#coin)" stroke="{hexc(shade(color, 0.6))}" stroke-width="{lw:.2f}"/>'
    )
    body += (
        f'<ellipse cx="{rx * 0.8:.2f}" cy="{ry * 0.5:.2f}" rx="{rx * 0.5:.2f}" '
        f'ry="{ry * 0.2:.2f}" fill="#ffffff" opacity="0.35"/>'
    )
    return doc(w, h, body, defs)


def star_svg(d: int, lit: bool, s: float = 1.0) -> str:
    """A five-point star: gold when lit, dark steel when not."""
    r = d / 2
    star = []
    for i in range(10):
        a = -math.pi / 2 + i * math.pi / 5
        rr = r * (0.96 if i % 2 == 0 else 0.42)
        star.append((r + rr * math.cos(a), r * 1.04 + rr * math.sin(a)))
    lw = max(0.8, 0.9 * s)
    if lit:
        defs = linear(
            "st",
            0,
            0,
            0,
            d,
            [(0, (255, 250, 200), 1), (0.5, (255, 205, 50), 1), (1, (215, 130, 10), 1)],
        )
        body = poly(star, "url(#st)", "#6a3c00", lw, join="round")
    else:
        defs = ""
        body = poly(star, "#2a2f40", "#5a6278", lw, join="round")
    return doc(d, d, body, defs)


def tile_svg(w: int, h: int, color: Color, s: float = 1.0) -> str:
    """A chamfered, glossy level tile in a difficulty's colour."""
    lw = max(1.0, 1.3 * s)
    c = max(3.0, 8 * s)
    outer = chamfer(lw, lw, w - lw, h - lw, c, c * 0.4)
    inner = inset_points(outer, max(2.0, 3 * s))
    defs = linear("rim", 0, 0, w, h, steel_stops())
    defs += linear(
        "b",
        0,
        0,
        0,
        h,
        [(0, shade(color, 0.35), 1), (0.5, shade(color, -0.1), 1), (1, shade(color, -0.5), 1)],
    )
    body = poly(outer, "url(#rim)", "#15181f", lw)
    body += poly(inner, "url(#b)", hexc(shade(color, -0.65)), lw)
    hi = inset_points(inner, lw)
    body += (
        f'<polyline points="{pts([hi[7], hi[0], hi[1]])}" fill="none" '
        f'stroke="#ffffff" stroke-width="{lw:.2f}" opacity="0.6"/>'
    )
    return doc(w, h, body, defs)


def keycap_svg(w: int, h: int, s: float = 1.0, color: Color = (150, 160, 180)) -> str:
    """A small key cap: dark top, lighter lip at the bottom."""
    lw = max(1.0, 1.0 * s)
    r = max(2.0, 4 * s)
    defs = linear(
        "k", 0, 0, 0, h, [(0, (58, 64, 82), 1), (0.8, (28, 32, 44), 1), (1, (14, 16, 22), 1)]
    )
    body = (
        f'<rect x="{lw / 2:.2f}" y="{lw / 2:.2f}" width="{w - lw:.2f}" height="{h - lw:.2f}" '
        f'rx="{r:.2f}" fill="url(#k)" stroke="{hexc(color)}" stroke-width="{lw:.2f}"/>'
    )
    body += (
        f'<line x1="{r:.2f}" y1="{lw * 1.8:.2f}" x2="{w - r:.2f}" y2="{lw * 1.8:.2f}" '
        f'stroke="#ffffff" stroke-width="{lw:.2f}" opacity="0.35"/>'
    )
    return doc(w, h, body, defs)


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
    w: int,
    h: int,
    s: float,
    frame: float = FRAME,
    cut: float = 18,
    accent: Color | None = None,
    inset_alpha: float = 0.9,
    rivets: bool = True,
) -> pygame.Surface:
    return svg.render(steel_panel_svg(w, h, s, frame, cut, accent, inset_alpha, rivets), (w, h))


def panel(target: pygame.Surface, rect: pygame.Rect, s: float, **kw) -> pygame.Rect:
    """A steel panel filling `rect`. Returns the rect of its dark inset, where
    text goes."""
    target.blit(panel_surface(rect.w, rect.h, _q(s), **kw), rect)
    return inset_of(rect, s, kw.get("frame", FRAME))


def inset_of(rect: pygame.Rect, s: float, frame: float = FRAME) -> pygame.Rect:
    """The dark glass area inside a panel of this rect."""
    f = round(max(3.0, frame * s)) + 2
    return rect.inflate(-2 * f, -2 * f)


@lru_cache(maxsize=256)
def plate_surface(
    w: int,
    h: int,
    s: float,
    edge: Color = INSET_EDGE,
    alpha: float = 0.88,
    cut: float = 10,
    lit: float = 0.0,
) -> pygame.Surface:
    return svg.render(plate_svg(w, h, s, edge, alpha, cut, lit), (w, h))


def plate(target: pygame.Surface, rect: pygame.Rect, s: float, **kw) -> None:
    target.blit(plate_surface(rect.w, rect.h, _q(s), **kw), rect)


def button_pad(rect: pygame.Rect, s: float) -> int:
    """The glow margin a button of this size keeps around itself."""
    return max(4, round(min(rect.h * 0.28, 16 * s)))


@lru_cache(maxsize=256)
def button_surface(
    w: int, h: int, color: Color, s: float, lit: bool, pad: int, skew: float = 18, cut: float = 12
) -> pygame.Surface:
    return svg.render(button_svg(w, h, color, s, lit, pad, skew, cut), (w + 2 * pad, h + 2 * pad))


def button(
    target: pygame.Surface,
    rect: pygame.Rect,
    color: Color,
    s: float,
    lit: bool = False,
    skew: float = 18,
    cut: float = 12,
) -> None:
    """A glossy button filling `rect`; its glow spills a little outside."""
    pad = button_pad(rect, s)
    surf = button_surface(rect.w, rect.h, color, _q(s), lit, pad, skew, cut)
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
def tile_surface(w: int, h: int, color: Color, s: float) -> pygame.Surface:
    return svg.render(tile_svg(w, h, color, s), (w, h))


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
        tile_surface,
        keycap_surface,
        glow_surface,
        icon_surface,
        asset_surface,
        mascot_surface,
    ):
        fn.cache_clear()


@lru_cache(maxsize=64)
def asset_surface(name: str, w: int, h: int) -> pygame.Surface:
    """An asset file drawn as it is, at `w` x `h`."""
    return svg.load(name, (w, h))


def glow_frame_svg(w: int, h: int, color: Color, s: float, pad: int) -> str:
    """A soft halo round a chamfered panel of `w` x `h`, inside a `pad` margin."""
    outer = chamfer(pad, pad, pad + w, pad + h, 18 * s, 18 * s * 0.45)
    body = ""
    for width, op in ((pad * 1.9, 0.07), (pad * 1.3, 0.12), (pad * 0.8, 0.2), (pad * 0.35, 0.4)):
        body += poly(outer, "none", hexc(shade(color, 0.2)), width, op, "round")
    return doc(w + 2 * pad, h + 2 * pad, body)


@lru_cache(maxsize=64)
def glow_frame_surface(w: int, h: int, color: Color, s: float, pad: int) -> pygame.Surface:
    return svg.render(glow_frame_svg(w, h, color, s, pad), (w + 2 * pad, h + 2 * pad))


def glow_frame(target: pygame.Surface, rect: pygame.Rect, color: Color, s: float) -> None:
    """A glow in `color` round a panel filling `rect` (draw it before the panel)."""
    pad = max(4, round(14 * s))
    target.blit(glow_frame_surface(rect.w, rect.h, color, _q(s), pad), (rect.x - pad, rect.y - pad))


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
