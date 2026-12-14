"""Drawing pieces for the song list: difficulty tabs, stars, song cards with
their level tile and CLEAR badge, the search box, the sort button, the START
button and the grade medal. Layout lives in screens/menu.py; this is only how
each piece looks (the art itself is in art.py)."""

from __future__ import annotations

from functools import lru_cache

import pygame

from drumgame.game import art, chrome, ui
from drumgame.songlist import MAX_STARS

# Difficulty colours, in chart order, as glossy arcade tabs.
DIFF_COLORS: tuple[ui.Color, ...] = (art.GREEN, art.BLUE, art.ORANGE, art.PURPLE, art.RED)
GRADE_FILLS = {"S": ui.GOLD_FILL, "A": ui.fill_from((110, 230, 140)),
               "B": ui.fill_from((110, 190, 255)), "C": ui.fill_from((245, 182, 70)),
               "D": ui.fill_from((240, 100, 100))}  # fmt: skip


# Difficulty names the arcade colours the same way whatever their position.
NAME_COLORS: dict[str, ui.Color] = {
    "easy": art.GREEN, "basic": art.GREEN, "beginner": art.GREEN, "novice": art.GREEN,
    "normal": art.BLUE, "advanced": art.BLUE, "medium": art.BLUE,
    "hard": art.ORANGE, "expert": art.RED, "extreme": art.RED, "master": art.PURPLE,
}  # fmt: skip


def diff_color(index: int, label: str = "") -> ui.Color:
    """A difficulty's colour: by its name when it is a familiar one, else by position."""
    return NAME_COLORS.get(label.strip().casefold(), DIFF_COLORS[index % len(DIFF_COLORS)])


def level_text(level: int | None) -> str:
    """A #DLEVEL (0 to 100) the way the arcade shows it: 71 -> '7.1'."""
    return "--" if level is None else f"{level / 10:.1f}"


def draw_stars(
    screen: pygame.Surface, right: int, cy: int, radius: int, filled: int, total: int = MAX_STARS
) -> int:
    """`total` stars ending at x=`right`, the first `filled` lit. Returns the left edge."""
    row = _star_row(radius, filled, total)
    rect = row.get_rect(midright=(right + (row.get_width() - _row_width(radius, total)) // 2, cy))
    screen.blit(row, rect)
    return right - _row_width(radius, total)


def _row_width(radius: int, total: int) -> int:
    return (total - 1) * round(radius * 2.5) + 2 * radius


@lru_cache(maxsize=64)
def _star_row(radius: int, filled: int, total: int) -> pygame.Surface:
    """A row of stars as one surface, so a card draws it in one blit."""
    step = round(radius * 2.5)
    d = max(4, round(radius * 2.4))
    on, off = art.star_surface(d, True, 1.0), art.star_surface(d, False, 1.0)
    w = (total - 1) * step + d
    row = pygame.Surface((w, d), pygame.SRCALPHA)
    for i in range(total):
        star = on if i < filled else off
        row.blit(star, (i * step, 0))
    return row


def draw_medal(
    screen: pygame.Surface, text: ui.Text, center: tuple[int, int], d: int, letter: str
) -> None:
    """A round medal with a grade letter on it: gold, or steel with no grade."""
    color = art.GOLD if letter in GRADE_FILLS else art.STEEL
    medal = art.medal_surface(d, color, round(text.scale, 3))
    screen.blit(medal, medal.get_rect(center=center))
    size = max(ui.CAPTION, round(d / text.scale * 0.62))
    ui.fancy(text, screen, letter, size, (center[0], center[1] + d // 40), GRADE_FILLS.get(
        letter, ui.CHROME_FILL), "center", outline=(60, 30, 0))  # fmt: skip


def clear_badge(screen: pygame.Surface, text: ui.Text, center: tuple[int, int]) -> pygame.Rect:
    """The gold CLEAR coin a played song wears."""
    px = text.px
    badge = art.badge_surface(px(84), px(40), art.GOLD, round(text.scale, 3))
    rect = badge.get_rect(center=center)
    screen.blit(badge, rect)
    ui.fancy(text, screen, "CLEAR", ui.CAPTION, rect.center, ((0, (120, 60, 0)), (1, (80, 36, 0))),
             "center", outline=(255, 236, 170))  # fmt: skip
    return rect


def draw_tab(
    screen: pygame.Surface,
    text: ui.Text,
    rect: pygame.Rect,
    label: str,
    color: ui.Color,
    active: bool,
    level: int | None = None,
) -> None:
    """A glossy difficulty tab: its name and, when the chart has one, its level."""
    px = text.px
    art.button(screen, rect, color, text.scale, lit=active, skew=12, cut=8)
    room = rect.w - px(30)
    name = text.fit(label.upper(), ui.CAPTION, room, True)
    light = art.shade(color, 0.6 if active else 0.35)
    cy = rect.centery - (px(9) if level is not None and rect.h >= px(50) else 0)
    ui.fancy(text, screen, name, ui.CAPTION, (rect.centerx, cy), ui.fill_from(light), "center",
             outline=art.shade(color, -0.75))  # fmt: skip
    if level is not None and rect.h >= px(50):
        text.draw(screen, f"Lv {level_text(level)}", ui.CAPTION, (rect.centerx, cy + px(20)),
                  ui.TEXT if active else ui.TEXT_DIM, "center")  # fmt: skip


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
    art.plate(screen, rect, text.scale, edge=(90, 200, 255) if active else art.INSET_EDGE,
              lit=1.0 if active else 0.0)  # fmt: skip
    x, cy = rect.left + px(20), rect.centery
    pygame.draw.circle(screen, ui.TEXT_DIM, (x + px(7), cy - px(2)), px(7), max(1, px(2)))
    pygame.draw.line(screen, ui.TEXT_DIM, (x + px(12), cy + px(3)), (x + px(18), cy + px(9)),
                     max(2, px(3)))  # fmt: skip
    tx = x + px(32)
    count_w = text.width(count, ui.CAPTION)
    room = rect.right - tx - count_w - px(34)
    if query:
        shown = text.fit(query, ui.BODY, room)
        r = text.draw(screen, shown, ui.BODY, (tx, cy), ui.TEXT, "midleft")
        if int(now * 2) % 2 == 0:  # a blinking caret
            pygame.draw.line(screen, (90, 200, 255), (r.right + px(3), cy - px(11)),
                             (r.right + px(3), cy + px(11)), max(1, px(2)))  # fmt: skip
    else:
        text.draw(screen, text.fit(placeholder, ui.CAPTION + 2, room), ui.CAPTION + 2, (tx, cy),
                  ui.TEXT_FAINT, "midleft")  # fmt: skip
    text.draw(screen, count, ui.CAPTION, (rect.right - px(20), cy), ui.TEXT_DIM, "midright")


def draw_sort(screen: pygame.Surface, text: ui.Text, rect: pygame.Rect, mode: str) -> None:
    """The sort button: the current order and the key that changes it."""
    px = text.px
    art.button(screen, rect, art.STEEL, text.scale, lit=True, skew=12, cut=8)
    cap = chrome.keycap(screen, text, "Tab", (rect.right - px(24), rect.centery), "midright")
    room = cap.left - rect.left - px(36)
    words = text.fit(f"SORT: {mode.upper()}", ui.CAPTION, room, True)
    ui.fancy(text, screen, words, ui.CAPTION, (rect.left + px(26), rect.centery), ui.CHROME_FILL,
             "midleft", outline=(20, 24, 36))  # fmt: skip


def draw_start(screen: pygame.Surface, text: ui.Text, rect: pygame.Rect, now: float) -> None:
    """The big gold START button."""
    px = text.px
    art.button(screen, rect, art.GOLD, text.scale, lit=True, skew=20, cut=14)
    big = ui.VALUE + 8 if rect.h >= px(76) else ui.VALUE
    ui.fancy(text, screen, "START", big, (rect.centerx, rect.top + rect.h * 0.4),
             ui.fill_from((255, 244, 200)), "center", outline=(90, 40, 0))  # fmt: skip
    if rect.h >= px(70):
        text.draw(screen, "PRESS ENTER TO PLAY", ui.CAPTION, (rect.centerx, rect.bottom - px(18)),
                  (60, 28, 0), "center", display=True)  # fmt: skip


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
    level: int | None = None,
) -> None:
    """One song in the list: a steel card with the jacket thumbnail, title and
    artist, the chosen difficulty's stars, a CLEAR badge once played and a
    level tile. `lit` runs 0 (far from the chosen one) to 1 (chosen)."""
    px = text.px
    s = text.scale
    chosen = lit > 0.99
    if chosen:
        art.glow_frame(screen, rect, art.GOLD, s)
    inner = art.panel(screen, rect, s, frame=8, cut=12, accent=art.GOLD if chosen else None,
                      rivets=False)  # fmt: skip
    color = diff_color(diff_index, diff_label)
    side = inner.h - px(8)
    slot = pygame.Rect(inner.left + px(6), inner.top + px(4), side, side)
    pygame.draw.rect(screen, (24, 28, 52), slot)
    if thumb is not None:
        screen.blit(thumb, thumb.get_rect(center=slot.center))
    else:
        initial = (title.strip()[:1] or "?").upper()
        ui.fancy(text, screen, initial, ui.TITLE, slot.center, ui.CHROME_FILL, "center",
                 outline=(10, 16, 40))  # fmt: skip
    pygame.draw.rect(screen, (230, 196, 90) if chosen else ui.KEYCAP_EDGE, slot, max(1, px(2)))

    # the level tile at the right end, in the difficulty's colour
    tile = pygame.Rect(0, 0, px(68), inner.h + px(4))
    tile.midright = (inner.right + px(2), inner.centery)
    screen.blit(art.tile_surface(tile.w, tile.h, color, round(s, 3)), tile)
    if tile.h >= px(52):
        text.draw(screen, "LEVEL", ui.CAPTION, (tile.centerx, tile.top + px(14)), ui.TEXT,
                  "center", display=True)  # fmt: skip
        ty = tile.top + tile.h * 0.64
    else:
        ty = tile.centery
    ui.fancy(text, screen, level_text(level), ui.BODY, (tile.centerx, ty), ui.CHROME_FILL,
             "center", outline=art.shade(color, -0.7))  # fmt: skip

    right = tile.left - px(14)
    tx = slot.right + px(14)
    row1, row2 = inner.top + inner.h * 0.3, inner.top + inner.h * 0.74
    reserve = 0
    if cleared:
        badge = clear_badge(screen, text, (right - px(42), round(row1)))
        reserve = right - badge.left + px(8)
    if stars_lit is not None:
        stars_left = draw_stars(screen, right, round(row2), px(7), stars_lit)
    else:
        stars_left = right
    name = text.fit(diff_label.upper(), ui.CAPTION, max(px(40), right - tx - px(160)), True)
    label_r = text.draw(screen, name, ui.CAPTION, (stars_left - px(10), row2),
                        art.shade(color, 0.35), "midright", display=True)  # fmt: skip
    title_color = ui.TEXT if lit > 0.5 else ui.TEXT_DIM
    room = max(px(60), right - reserve - tx)
    text.draw(screen, text.fit(title, ui.BODY, room, True), ui.BODY, (tx, row1),
              (255, 232, 160) if chosen else title_color, "midleft", display=True)  # fmt: skip
    if artist:
        room = max(px(40), label_r.left - tx - px(12))
        text.draw(screen, text.fit(artist, ui.CAPTION, room), ui.CAPTION, (tx, row2),
                  ui.TEXT_DIM if lit > 0.3 else ui.TEXT_FAINT, "midleft")  # fmt: skip
