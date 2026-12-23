"""Drawing pieces for the song list: difficulty rows and tabs, stars, white song
cards with their level box and CLEAR flag, the search box, the sort tabs, the
START button and the grade medal. Layout lives in screens/menu.py; this is only how
each piece looks (the art itself is in art.py)."""

from __future__ import annotations

from functools import lru_cache

import pygame

from drumgame.game import art, chrome, ui
from drumgame.songlist import MAX_STARS, SORT_MODES

# Difficulty colours, in chart order, as on the arcade machine.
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
    """A cymbal with a grade letter on it: gold, or grey with no grade."""
    color = art.GOLD if letter in GRADE_FILLS else art.STEEL
    medal = art.medal_surface(d, color, round(text.scale, 3))
    screen.blit(medal, medal.get_rect(center=center))
    size = max(ui.CAPTION, round(d / text.scale * 0.68))
    fill = GRADE_FILLS.get(letter, ui.CHROME_FILL)
    ui.fancy(text, screen, letter, size, center, fill, "center")


def clear_badge(screen: pygame.Surface, text: ui.Text, center: tuple[int, int]) -> pygame.Rect:
    """The CLEAR flag a played song wears."""
    px = text.px
    badge = art.badge_surface(px(76), px(24), art.GREEN, round(text.scale, 3))
    rect = badge.get_rect(center=center)
    screen.blit(badge, rect)
    text.draw(screen, "CLEAR", ui.CAPTION, rect.center, ui.TEXT, "center", display=True)
    return rect


def level_box(screen: pygame.Surface, text: ui.Text, rect: pygame.Rect, level: int | None,
              color: ui.Color, size: int, label: str = "") -> None:  # fmt: skip
    """A level in white on black over a strip of its difficulty's colour, which
    carries the difficulty's name when `label` is given."""
    px = text.px
    art.well(screen, rect, text.scale)
    if label:
        tab = pygame.Rect(
            0, rect.top, min(rect.w, text.width(label, ui.CAPTION, True) + px(18)), px(22)
        )
        tab.right = rect.right
        pygame.draw.rect(screen, color, tab, border_radius=px(4))
        text.draw(screen, label, ui.CAPTION, tab.center, art.ink_on(color), "center", display=True)
        cy = tab.bottom + (rect.bottom - tab.bottom) // 2
    else:
        foot = max(2, px(6))
        pygame.draw.rect(screen, color, (rect.left, rect.bottom - foot, rect.w, foot),
                         border_radius=px(2))  # fmt: skip
        cy = rect.top + (rect.h - foot) // 2
    ui.fancy(text, screen, level_text(level), size, (rect.centerx, cy), ui.CHROME_FILL, "center",
             outline=ui.WELL, tabular=True)  # fmt: skip


def draw_difficulty(
    screen: pygame.Surface,
    text: ui.Text,
    rect: pygame.Rect,
    label: str,
    color: ui.Color,
    active: bool,
    level: int | None,
    note: str = "",
) -> None:
    """One row of the difficulty stack: the name on a flag in its colour, your
    best (`note`), and the level big in a black box. The chosen one is framed."""
    px = text.px
    s = text.scale
    if active:
        frame = rect.inflate(px(10), px(10))
        pygame.draw.rect(screen, art.GOLD, frame.inflate(px(5), px(5)), border_radius=px(9))
        pygame.draw.rect(screen, art.ORANGE, frame, border_radius=px(7))
        x = frame.left - px(4)
        pygame.draw.polygon(screen, art.ORANGE, [(x - px(16), rect.centery - px(12)),
                            (x, rect.centery), (x - px(16), rect.centery + px(12))])  # fmt: skip
    pygame.draw.rect(screen, art.INDIGO if active else art.INDIGO_DEEP, rect, border_radius=px(4))
    box = pygame.Rect(0, 0, px(110), rect.h - px(6))
    box.midright = (rect.right - px(3), rect.centery)
    art.well(screen, box, s)
    ui.fancy(text, screen, level_text(level), ui.VALUE + (6 if rect.h >= px(46) else -6),
             (box.right - px(12), box.centery), ui.CHROME_FILL, "midright", outline=ui.WELL,
             tabular=True)  # fmt: skip
    flag_h = min(px(28), rect.h - px(8))
    name = text.fit(label.upper(), ui.CAPTION, rect.w // 2 - px(40), True)
    fw = max(px(104), text.width(name, ui.CAPTION, True) + px(34))
    flag = pygame.Rect(rect.left + px(6), rect.centery - flag_h // 2, fw, flag_h)
    screen.blit(art.badge_surface(flag.w, flag.h, color, round(s, 3)), flag)
    text.draw(screen, name, ui.CAPTION, flag.center, art.ink_on(color), "center", display=True)
    if note:
        text.draw(screen, note, ui.CAPTION, (box.left - px(10), rect.centery),
                  ui.LABEL if active else ui.TEXT_DIM, "midright")  # fmt: skip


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
    art.plate(screen, rect, text.scale, edge=art.GOLD if active else art.EDGE,
              lit=1.0 if active else 0.0)  # fmt: skip
    x, cy = rect.left + px(16), rect.centery
    pygame.draw.circle(screen, ui.TEXT_DIM, (x + px(7), cy - px(2)), px(7), max(1, px(2)))
    pygame.draw.line(screen, ui.TEXT_DIM, (x + px(12), cy + px(3)), (x + px(18), cy + px(9)),
                     max(2, px(3)))  # fmt: skip
    tx = x + px(30)
    count_w = text.width(count, ui.CAPTION)
    room = rect.right - tx - count_w - px(30)
    if query:
        shown = text.fit(query, ui.BODY, room)
        r = text.draw(screen, shown, ui.BODY, (tx, cy), ui.TEXT, "midleft")
        if int(now * 2) % 2 == 0:  # a blinking caret
            pygame.draw.line(screen, art.GOLD, (r.right + px(3), cy - px(11)),
                             (r.right + px(3), cy + px(11)), max(1, px(2)))  # fmt: skip
    else:
        text.draw(screen, text.fit(placeholder, ui.CAPTION, room), ui.CAPTION, (tx, cy),
                  ui.TEXT_DIM, "midleft")  # fmt: skip
    text.draw(screen, count, ui.CAPTION, (rect.right - px(16), cy), ui.LABEL, "midright")


def draw_sort(
    screen: pygame.Surface,
    text: ui.Text,
    rect: pygame.Rect,
    mode: str,
    modes: tuple[str, ...] = SORT_MODES,
) -> dict[str, pygame.Rect]:
    """The sort orders as a row of tabs, the current one lit, with the key that
    moves along them while the hints show. Returns each order's tab, and that
    key's rect as "Tab"."""
    px = text.px
    out: dict[str, pygame.Rect] = {}
    room = rect.w
    if chrome.hints_visible():
        out["Tab"] = chrome.keycap(screen, text, "Tab", (rect.right, rect.centery), "midright")
        room = out["Tab"].left - px(12) - rect.left
    step = room // len(modes)
    for i, name in enumerate(modes):
        tab = pygame.Rect(rect.left + i * step, rect.top, step + px(4), rect.h)
        on = name == mode
        if not on:
            art.button(screen, tab, art.BLUE, text.scale, skew=12)
        out[name] = tab
    on_tab = out[mode]
    art.button(screen, on_tab, art.GOLD, text.scale, lit=True, skew=12)
    for name in modes:
        words = text.fit(name.upper(), ui.CAPTION, step - px(18), True)
        color = ui.INK if name == mode else ui.TEXT
        text.draw(screen, words, ui.CAPTION, out[name].center, color, "center", display=True)
    return out


def draw_start(screen: pygame.Surface, text: ui.Text, rect: pygame.Rect, now: float) -> None:
    """The big START button; its arrows step forward once a second."""
    px = text.px
    art.button(screen, rect, art.ORANGE, text.scale, lit=True, skew=24)
    size = ui.VALUE + 12 if rect.h >= px(60) else ui.TITLE
    word = ui.fancy(text, screen, "START", size, (rect.left + rect.w * 0.44, rect.centery),
                    ui.CHROME_FILL, "center")  # fmt: skip
    a = max(px(7), rect.h // 6)
    lit = int(now * 3) % 3
    for i in range(3):
        x = word.right + px(18) + i * (a + px(5))
        color = ui.LABEL if i == lit else (255, 190, 160)
        pygame.draw.polygon(screen, color, [(x, rect.centery - a), (x + a, rect.centery),
                                            (x, rect.centery + a)])  # fmt: skip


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
    cleared: bool,
    chosen: bool,
    level: int | None = None,
) -> None:
    """One song in the list: a white card with a stripe in the difficulty's
    colour, the jacket, title and artist, a CLEAR flag once played, and the
    level in a black box. The chosen one is framed in orange."""
    px = text.px
    art.card(screen, rect, text.scale, lit=chosen)
    color = diff_color(diff_index, diff_label)
    stripe = pygame.Rect(rect.left + px(4), rect.top + px(4), px(9), rect.h - px(8))
    pygame.draw.rect(screen, color, stripe)
    side = rect.h - px(8)
    slot = pygame.Rect(stripe.right + px(5), rect.top + px(4), side, side)
    pygame.draw.rect(screen, art.INDIGO, slot)
    if thumb is not None:
        screen.blit(thumb, thumb.get_rect(center=slot.center))
    else:
        initial = (title.strip()[:1] or "?").upper()
        ui.fancy(text, screen, initial, ui.TITLE, slot.center, ui.CHROME_FILL, "center")

    box = pygame.Rect(0, 0, px(74), rect.h - px(10))
    box.midright = (rect.right - px(5), rect.centery)
    level_box(screen, text, box, level, color, ui.TITLE)

    right = box.left - px(12)
    if cleared:
        right = clear_badge(screen, text, (right - px(38), rect.centery)).left - px(10)
    tx = slot.right + px(12)
    room = max(px(40), right - tx)
    row1 = rect.centery - (px(11) if artist and rect.h >= px(44) else 0)
    size = ui.BODY + 2
    text.draw(screen, text.fit(title, size, room, True), size, (tx, row1),
              ui.INK_HOT if chosen else ui.INK, "midleft", display=True)  # fmt: skip
    if row1 != rect.centery:
        text.draw(screen, text.fit(artist, ui.CAPTION, room), ui.CAPTION,
                  (tx, rect.centery + px(14)), ui.INK_DIM, "midleft")  # fmt: skip
