"""Drawing pieces for the song list: sheared jacket art, stars, difficulty tabs,
song cards, the search box and the START button. Layout lives in
screens/menu.py; this is only how each piece looks."""

from __future__ import annotations

import math

import pygame

from drumgame.game import theme, ui
from drumgame.songlist import MAX_STARS

DIFF_COLORS: tuple[ui.Color, ...] = (
    (110, 220, 140),  # green
    theme.CYAN,
    theme.YELLOW,
    theme.PINK,
    theme.VIOLET,
)
STAR_ON: ui.Color = theme.YELLOW
STAR_OFF: ui.Color = (58, 46, 96)


def diff_color(index: int) -> ui.Color:
    return DIFF_COLORS[index % len(DIFF_COLORS)]


def shear(src: pygame.Surface, skew: int) -> pygame.Surface:
    """`src` leaned to the right by `skew` pixels at the top, to sit inside a
    skewed frame. The result is `skew` pixels wider."""
    w, h = src.get_size()
    out = pygame.Surface((w + skew, h), pygame.SRCALPHA)
    for y in range(h):
        offset = round(skew * (1 - y / max(1, h - 1)))
        out.blit(src, (offset, y), pygame.Rect(0, y, w, 1))
    return out


def star_points(cx: float, cy: float, r: float) -> list[tuple[float, float]]:
    pts = []
    for i in range(10):
        a = -math.pi / 2 + i * math.pi / 5
        rad = r if i % 2 == 0 else r * 0.45
        pts.append((cx + rad * math.cos(a), cy + rad * math.sin(a)))
    return pts


def draw_stars(
    screen: pygame.Surface, right: int, cy: int, radius: int, filled: int, total: int = MAX_STARS
) -> int:
    """`total` stars ending at x=`right`, the first `filled` lit. Returns the left edge."""
    step = round(radius * 2.5)
    x = right - radius
    for i in reversed(range(total)):
        pygame.draw.polygon(screen, STAR_ON if i < filled else STAR_OFF, star_points(x, cy, radius))
        x -= step
    return x + step - radius


def badge(
    screen: pygame.Surface, text: ui.Text, rect: pygame.Rect, label: str, color: ui.Color, skew: int
) -> None:
    theme.skewed(screen, rect, skew, theme.CARD, color, 235, max(1, text.px(2)))
    text.draw(screen, label, ui.CAPTION - 2, rect.center, color, "center", display=True)


def draw_tab(
    screen: pygame.Surface,
    text: ui.Text,
    rect: pygame.Rect,
    label: str,
    color: ui.Color,
    active: bool,
) -> None:
    skew = text.px(14)
    if active:
        theme.glow(screen, rect, color, text.px(10), 0.5, skew)
        theme.skewed(screen, rect, skew, mix_fill(color), color, 240, max(2, text.px(3)))
        label_color = theme.TEXT_GLOW
    else:
        theme.skewed(screen, rect, skew, theme.CARD, theme.CARD_EDGE, 200, max(1, text.px(2)))
        label_color = ui.TEXT_DIM
    text.draw(screen, label.upper(), ui.CAPTION, rect.center, label_color, "center", display=True)


def mix_fill(color: ui.Color) -> ui.Color:
    """A dark tint of `color`, for the inside of a lit panel."""
    return ui.mix(theme.CARD, color, 0.28)


def draw_search(
    screen: pygame.Surface,
    text: ui.Text,
    rect: pygame.Rect,
    query: str,
    placeholder: str,
    count: str,
    now: float,
) -> None:
    px = text.px
    active = bool(query)
    theme.skewed(screen, rect, px(10), theme.CARD, theme.CYAN if active else theme.CARD_EDGE, 220)
    x, cy = rect.left + px(26), rect.centery
    # a small magnifier
    pygame.draw.circle(screen, ui.TEXT_DIM, (x + px(6), cy - px(2)), px(6), max(1, px(2)))
    pygame.draw.line(
        screen, ui.TEXT_DIM, (x + px(10), cy + px(3)), (x + px(16), cy + px(9)), max(1, px(2))
    )
    tx = x + px(28)
    room = rect.right - tx - px(80)
    if query:
        shown = text.fit(query, ui.BODY, room)
        r = text.draw(screen, shown, ui.BODY, (tx, cy), ui.TEXT, "midleft")
        if int(now * 2) % 2 == 0:  # a blinking caret
            pygame.draw.line(
                screen,
                theme.CYAN,
                (r.right + px(3), cy - px(10)),
                (r.right + px(3), cy + px(10)),
                max(1, px(2)),
            )
    else:
        text.draw(
            screen,
            text.fit(placeholder, ui.CAPTION + 2, room),
            ui.CAPTION + 2,
            (tx, cy),
            ui.TEXT_FAINT,
            "midleft",
        )
    text.draw(screen, count, ui.CAPTION, (rect.right - px(24), cy), ui.TEXT_DIM, "midright")


def draw_sort(screen: pygame.Surface, text: ui.Text, rect: pygame.Rect, mode: str) -> None:
    px = text.px
    theme.skewed(screen, rect, px(10), theme.CARD, theme.CARD_EDGE, 220)
    text.draw(
        screen,
        f"SORT  {mode.upper()}",
        ui.CAPTION,
        (rect.left + px(26), rect.centery),
        ui.TEXT,
        "midleft",
        display=True,
    )
    text.draw(
        screen,
        "TAB",
        ui.CAPTION - 4,
        (rect.right - px(22), rect.centery),
        theme.CYAN,
        "midright",
        display=True,
    )


def draw_start(screen: pygame.Surface, text: ui.Text, rect: pygame.Rect, now: float) -> None:
    skew = text.px(26)
    theme.glow(screen, rect, theme.YELLOW, text.px(16), 0.45 + 0.35 * theme.pulse(now, 1.2), skew)
    theme.skewed(screen, rect, skew, theme.YELLOW, theme.TEXT_GLOW, 255, max(2, text.px(3)))
    text.draw(
        screen,
        "START!",
        ui.VALUE,
        (rect.centerx, rect.centery),
        (60, 24, 8),
        "center",
        display=True,
    )


def draw_card(
    screen: pygame.Surface,
    text: ui.Text,
    rect: pygame.Rect,
    *,
    title: str,
    artist: str,
    thumb: pygame.Surface | None,
    diff_label: str,
    diff_index: int,
    stars_lit: int | None,
    cleared: bool,
    lit: float,
    now: float,
) -> None:
    """One song in the list. `lit` runs 0 (far from the chosen one) to 1 (chosen)."""
    px = text.px
    skew = px(20)
    color = theme.CYAN if lit > 0.99 else theme.PINK
    theme.neon_card(
        screen,
        rect,
        color,
        skew,
        0.55 + 0.45 * theme.pulse(now) if lit > 0.99 else 0.15 * lit,
        max(2, px(3)) if lit > 0.99 else 2,
    )
    side = rect.height - px(16)
    slot = pygame.Rect(rect.left + skew + px(10), rect.top + px(8), side, side)
    pygame.draw.rect(screen, (24, 14, 52), slot, border_radius=px(4))
    if thumb is not None:
        screen.blit(thumb, thumb.get_rect(center=slot.center))
    else:
        initial = (title.strip()[:1] or "?").upper()
        text.draw(screen, initial, ui.TITLE, slot.center, theme.CARD_EDGE, "center", display=True)
    pygame.draw.rect(
        screen, theme.CARD_EDGE if lit < 0.99 else theme.CYAN, slot, 1, border_radius=px(4)
    )

    right = rect.right - skew - px(14)
    # right block: CLEAR badge on top, the chosen difficulty and its stars below
    reserve = px(120)
    if cleared:
        badge(
            screen,
            text,
            pygame.Rect(right - px(70), rect.top + px(8), px(70), px(22)),
            "CLEAR",
            theme.YELLOW,
            px(8),
        )
    cy = rect.bottom - px(22)
    if stars_lit is not None:
        left = draw_stars(screen, right, cy, px(6), stars_lit)
        reserve = right - left + px(10)
        text.draw(
            screen,
            diff_label.upper(),
            ui.CAPTION - 2,
            (left - px(12), cy),
            diff_color(diff_index),
            "midright",
            display=True,
        )
        reserve += px(110)
    else:
        text.draw(
            screen,
            diff_label.upper(),
            ui.CAPTION - 2,
            (right, cy),
            diff_color(diff_index),
            "midright",
            display=True,
        )
        reserve += px(60)
    tx = slot.right + px(16)
    room = max(px(60), right - tx - reserve + px(100))
    title_color = theme.TEXT_GLOW if lit > 0.99 else ui.TEXT_DIM
    text.draw(
        screen,
        text.fit(title, ui.BODY, room, True),
        ui.BODY,
        (tx, rect.top + px(9)),
        title_color,
        display=True,
    )
    if artist:
        text.draw(
            screen,
            text.fit(artist, ui.CAPTION, room),
            ui.CAPTION,
            (tx, rect.top + px(38)),
            ui.TEXT_DIM if lit > 0.5 else ui.TEXT_FAINT,
        )
