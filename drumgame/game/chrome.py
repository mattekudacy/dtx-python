"""Screen furniture shared by every screen: the title plate, the status bar
along the bottom, key hints drawn as key caps, small section labels and the
yes/no dialog. Built from the art kit (art.py); sizes are design pixels."""

from __future__ import annotations

import pygame

from drumgame.game import art, pointer, ui
from drumgame.game.pointer import Zones

HINT_GAP = 22  # between one key hint and the next
# Keys as the hint strings spell them, longest first so "Up Down" wins over "Up".
KEY_NAMES = (
    "Left Right",
    "Up Down",
    "Backspace",
    "Delete",
    "Shift",
    "Enter",
    "Space",
    "[ ]",
    "1 2",
    "Esc",
    "Tab",
    "F11",
    "F1",
    "F3",
    "Del",
)
SINGLE_KEYS = frozenset("RWT3")
REMINDER = "F1 keys"  # what stays on screen when the hints are hidden


def split_hint(segment: str) -> tuple[str, str]:
    """'Enter open' -> ('Enter', 'open'). ('', segment) when no key leads it."""
    for name in KEY_NAMES:
        if segment == name or segment.startswith(name + " "):
            return name, segment[len(name) :].strip()
    head, _, rest = segment.partition(" ")
    if head in SINGLE_KEYS:
        return head, rest
    return "", segment


_hints = {"visible": True}


def hints_visible() -> bool:
    return _hints["visible"]


def set_hints(visible: bool) -> None:
    """Show or hide every key-hint line (F1). Hidden, only a small "F1 keys"
    reminder stays so the way back is never lost."""
    _hints["visible"] = bool(visible)


def hint_segments(hints: str) -> list[tuple[str, str]]:
    """A hint line ("Up Down choose    Enter open") as (key, what it does) pairs."""
    return [split_hint(seg.strip()) for seg in hints.split("    ") if seg.strip()]


def keycap(
    screen: pygame.Surface, text: ui.Text, label: str, pos: tuple[int, int], anchor: str = "midleft"
) -> pygame.Rect:
    """A key cap with `label` on it. Returns its rect."""
    px = text.px
    tw = text.width(label, ui.CAPTION)
    cap = pygame.Rect(0, 0, max(px(30), tw + px(14)), px(28))
    setattr(cap, anchor, pos)
    screen.blit(art.keycap_surface(cap.w, cap.h, round(text.scale, 3)), cap)
    text.draw(screen, label, ui.CAPTION, (cap.centerx, cap.centery), ui.TEXT, "center")
    return cap


def hints_width(text: ui.Text, hints: str) -> int:
    px = text.px
    total = 0
    for key, label in hint_segments(hints):
        if key:
            total += max(px(30), text.width(key, ui.CAPTION) + px(14)) + px(6)
        total += text.width(label, ui.CAPTION) + px(HINT_GAP)
    return max(0, total - px(HINT_GAP))


def key_hints(
    screen: pygame.Surface,
    text: ui.Text,
    hints: str,
    pos: tuple[int, int],
    width: int,
    align: str = "left",
    color: ui.Color = ui.TEXT_DIM,
) -> None:
    """Draw a hint line as key caps and labels, vertically centred on pos[1],
    starting at pos[0] (or ending there with align="right"). Hints that do not
    fit in `width` are dropped from the end; if even the first does not fit,
    the line is drawn as plain text, shortened."""
    px = text.px
    if not _hints["visible"]:
        hints = REMINDER
    segments = hint_segments(hints)
    while segments and hints_width(text, "    ".join(_join(s) for s in segments)) > width:
        segments.pop()
    if not segments:
        text.draw(screen, text.fit(hints, ui.CAPTION, width), ui.CAPTION, pos, color, "midleft")
        return
    shown = "    ".join(_join(s) for s in segments)
    x = pos[0] - (hints_width(text, shown) if align == "right" else 0)
    y = pos[1]
    for key, label in segments:
        start = x
        if key:
            x = keycap(screen, text, key, (x, y)).right + px(6)
        r = text.draw(screen, label, ui.CAPTION, (x, y), color, "midleft")
        x = r.right + px(HINT_GAP)
        if key:
            _hint_zones(key, pygame.Rect(start, y - px(16), r.right - start, px(32)))


def _hint_zones(key: str, area: pygame.Rect) -> None:
    """Make a drawn hint clickable: one target per key it names."""
    names = pointer.KEY_PARTS.get(key, (key,))
    part = max(1, area.width // len(names))
    for i, name in enumerate(names):
        pointer.HINTS.add(
            pygame.Rect(area.left + i * part, area.top, part, area.height), ("key", name)
        )


def _join(segment: tuple[str, str]) -> str:
    return f"{segment[0]} {segment[1]}".strip()


def title_plate(
    screen: pygame.Surface,
    text: ui.Text,
    title: str,
    back: bool = True,
    x: int | None = None,
    y: int | None = None,
) -> pygame.Rect:
    """A steel plate in the top-left corner holding a screen's title in gold,
    with a back arrow when Esc goes back somewhere. Returns the plate's rect."""
    px = text.px
    x = px(36) if x is None else x
    y = px(22) if y is None else y
    arrow = px(40) if back else 0
    plate = pygame.Rect(x, y, text.width(title, ui.VALUE, True) + arrow + px(80), px(82))
    inner = art.panel(screen, plate, text.scale, cut=16)
    cx = inner.left + px(18)
    if back:
        cy = inner.centery
        pts = [(cx, cy), (cx + px(22), cy - px(15)), (cx + px(22), cy + px(15))]
        pygame.draw.polygon(screen, (255, 206, 80), pts)
        pygame.draw.polygon(screen, (60, 30, 0), pts, max(1, px(2)))
        cx += arrow
    ui.fancy(text, screen, title, ui.VALUE, (cx, inner.centery + px(2)), anchor="midleft")
    return plate


def label(
    screen: pygame.Surface,
    text: ui.Text,
    words: str,
    pos: tuple[int, int],
    color: ui.Color = ui.LABEL,
    anchor: str = "topleft",
) -> pygame.Rect:
    """A small caps heading on a dark inset ("SCORE", "TIMING")."""
    return text.draw(screen, words.upper(), ui.CAPTION, pos, color, anchor, display=True)


def status_bar(screen: pygame.Surface, text: ui.Text, height: int = 60) -> pygame.Rect:
    """The steel bar along the bottom of a menu screen. Returns its inset."""
    w, h = screen.get_size()
    rect = pygame.Rect(
        -text.px(4), h - text.px(height), w + text.px(8), text.px(height) + text.px(4)
    )
    return art.panel(screen, rect, text.scale, cut=14, frame=9)


def led(screen: pygame.Surface, text: ui.Text, center: tuple[int, int], on: bool) -> None:
    """A round status light: green when on, amber when not."""
    color = (80, 235, 120) if on else (255, 186, 60)
    d = text.px(26)
    glow = art.glow_surface(d, color, 0.9)
    screen.blit(glow, glow.get_rect(center=center))
    pygame.draw.circle(screen, color, center, text.px(6))
    pygame.draw.circle(
        screen,
        (255, 255, 255),
        (center[0] - text.px(2), center[1] - text.px(2)),
        max(1, text.px(2)),
    )


_wrapped: dict[tuple, tuple[str, ...]] = {}


def wrap(words: str, font: pygame.font.Font, width: int) -> list[str]:
    """Break `words` into lines no wider than `width` (a word wider than that stays whole)."""
    key = (words, font, width)
    done = _wrapped.get(key)
    if done is None:
        if len(_wrapped) > 500:
            _wrapped.clear()
        done = _wrapped[key] = tuple(_wrap(words, font, width))
    return list(done)


def _wrap(words: str, font: pygame.font.Font, width: int) -> list[str]:
    lines: list[str] = []
    line = ""
    for word in words.split():
        trial = f"{line} {word}".strip()
        if line and font.size(trial)[0] > width:
            lines.append(line)
            line = word
        else:
            line = trial
    if line:
        lines.append(line)
    return lines


def shade_screen(screen: pygame.Surface, alpha: int = 170) -> None:
    veil = pygame.Surface(screen.get_size(), pygame.SRCALPHA)
    veil.fill((4, 5, 14, alpha))
    screen.blit(veil, (0, 0))


def dialog(
    screen: pygame.Surface,
    text: ui.Text,
    question: str,
    detail: str,
    zones: Zones | None = None,
) -> pygame.Rect:
    """A question on a steel panel over the dimmed screen, with YES (Enter)
    and NO (Esc) buttons."""
    px = text.px
    w, h = screen.get_size()
    shade_screen(screen)
    card = pygame.Rect(0, 0, min(px(780), w - px(60)), px(300))
    card.center = (w // 2, h // 2)
    inner = art.panel(screen, card, text.scale, accent=art.GOLD)
    room = inner.width - px(56)
    x = inner.left + px(28)
    title = text.fit(question.upper(), ui.TITLE + 4, room, True)
    ui.fancy(text, screen, title, ui.TITLE + 4, (x, inner.top + px(26)))
    y = inner.top + px(86)
    font = text.font(ui.BODY)
    for line in wrap(detail, font, room)[:3]:
        text.draw(screen, line, ui.BODY, (x, y), ui.TEXT_DIM)
        y += font.get_linesize() + px(4)
    bw, bh = min(px(220), room // 2 - px(20)), px(52)
    for i, (key, word, color) in enumerate((("Enter", "YES", art.GREEN), ("Esc", "NO", art.RED))):
        b = pygame.Rect(x + i * (bw + px(30)), inner.bottom - bh - px(20), bw, bh)
        button(screen, text, b, color, key, word, lit=i == 0)
        if zones is not None:
            zones.add(b, word.lower())
    return card


def button(
    screen: pygame.Surface,
    text: ui.Text,
    rect: pygame.Rect,
    color: art.Color,
    key: str,
    word: str,
    lit: bool = False,
) -> None:
    """A small glossy button with a key cap and a word: [Enter] YES."""
    px = text.px
    art.button(screen, rect, color, text.scale, lit=lit, skew=12, cut=8)
    cap = keycap(screen, text, key, (rect.left + px(26), rect.centery))
    ui.fancy(
        text,
        screen,
        word,
        ui.BODY,
        (cap.right + px(12), rect.centery),
        ui.fill_from(art.shade(color, 0.6)),
        "midleft",
        outline=art.shade(color, -0.75),
    )


def hint_lines(text: ui.Text, hints: str, width: int) -> list[str]:
    """`hints` packed onto as few lines as fit in `width`, none dropped."""
    lines: list[str] = []
    for key, what in hint_segments(hints):
        segment = _join((key, what))
        trial = f"{lines[-1]}    {segment}" if lines else segment
        if lines and hints_width(text, trial) <= width:
            lines[-1] = trial
        else:
            lines.append(segment)
    return lines


def key_hints_block(screen: pygame.Surface, text: ui.Text, hints: str, pos: tuple[int, int],
                    width: int, line_h: int, align: str = "left",
                    color: ui.Color = ui.TEXT_DIM) -> int:  # fmt: skip
    """Key hints over as many lines as they need, the first centred on pos[1].
    Returns how many lines were drawn."""
    if not _hints["visible"]:
        hints = REMINDER
    lines = hint_lines(text, hints, width)
    for i, line in enumerate(lines):
        if align == "center":
            x = pos[0] - hints_width(text, line) // 2
            key_hints(screen, text, line, (x, pos[1] + i * line_h), width, "left", color)
        else:
            key_hints(screen, text, line, (pos[0], pos[1] + i * line_h), width, align, color)
    return len(lines)


def list_row(
    screen: pygame.Surface,
    text: ui.Text,
    rect: pygame.Rect,
    chosen: bool,
    color: art.Color = art.BLUE,
) -> int:
    """One row of a list (a setting, a warm-up, a pad): dark glass with a steel
    edge, lit with a glow and a gold marker when chosen. Returns the x where
    the row's text starts."""
    px = text.px
    if chosen:
        art.glow_frame(screen, rect, color, text.scale)
    edge = art.mix(color, art.WHITE, 0.25) if chosen else art.INSET_EDGE
    art.plate(screen, rect, text.scale, edge=edge, alpha=0.92, cut=12, lit=1.0 if chosen else 0.0)
    x = rect.left + px(18)
    if chosen:
        cy, size = rect.centery, max(px(8), min(px(12), rect.height // 4))
        pts = [(x, cy - size), (x + size, cy), (x, cy + size)]
        pygame.draw.polygon(screen, (255, 200, 60), pts)
        pygame.draw.polygon(screen, (90, 50, 0), pts, max(1, px(1)))
    return x + px(22)


def screen_frame(
    screen: pygame.Surface,
    text: ui.Text,
    title: str,
    hints: str,
    status: tuple[str, bool] | None = None,
    back: bool = True,
    status_h: int = 56,
    notice: tuple[str, ui.Color] | None = None,
) -> tuple[pygame.Rect, pygame.Rect]:
    """The title plate top left and the status bar along the bottom, with the
    key hints on the right and, given (words, ok), a status light on the left.
    Returns the plate and the room left between them for the screen's content.
    Pass `notice` (words, colour) to show a short message on the bar's left."""
    px = text.px
    w, h = screen.get_size()
    plate = title_plate(screen, text, title, back)
    bar = status_bar(screen, text, status_h)
    hint_room = bar.width - px(48)
    if status is not None:
        words, ok = status
        led(screen, text, (bar.left + px(24), bar.centery), ok)
        room = min(bar.width // 3, bar.width - hints_width(text, hints) - px(80))
        shown = text.draw(
            screen,
            text.fit(words, ui.CAPTION + 2, max(px(80), room)),
            ui.CAPTION + 2,
            (bar.left + px(42), bar.centery),
            ui.TEXT,
            "midleft",
        )
        hint_room = bar.right - shown.right - px(48)
    elif notice is not None:
        room = bar.width - hints_width(text, hints) - px(60)
        if room > px(160):
            box = message(screen, text, notice[0], (bar.left + px(8), bar.centery), room, notice[1])
            hint_room = bar.right - box.right - px(40)
    key_hints(screen, text, hints, (bar.right - px(16), bar.centery), hint_room, "right", ui.TEXT)
    top = plate.bottom + px(20)
    content = pygame.Rect(px(36), top, w - 2 * px(36), h - px(status_h) - px(16) - top)
    return plate, content


def message(
    screen: pygame.Surface,
    text: ui.Text,
    words: str,
    pos: tuple[int, int],
    width: int,
    color: ui.Color = ui.WARN,
    anchor: str = "midleft",
) -> pygame.Rect:
    """A short notice on a glowing plate, placed by its `anchor` at `pos`."""
    px = text.px
    shown = text.fit(words, ui.BODY, width - px(48))
    box = pygame.Rect(0, 0, text.width(shown, ui.BODY) + px(48), px(42))
    setattr(box, anchor, pos)
    art.plate(screen, box, text.scale, edge=color, lit=0.6)
    text.draw(screen, shown, ui.BODY, box.center, color, "center")
    return box


def help_panel(
    screen: pygame.Surface,
    text: ui.Text,
    rect: pygame.Rect,
    title: str,
    words: str,
    accent: art.Color = art.BLUE,
) -> pygame.Rect:
    """A steel panel with a title and some wrapped words, only as tall as it
    needs to be (up to `rect`'s height). Returns the panel's rect."""
    px = text.px
    frame = px(art.FRAME) + px(20)
    room = rect.width - 2 * frame - px(8)
    font = text.font(ui.BODY)
    line_h = font.get_linesize() + px(4)
    lines = wrap(words, font, room)
    height = min(rect.height, 2 * frame + px(54) + line_h * len(lines) + px(6))
    panel = pygame.Rect(rect.left, rect.top, rect.width, height)
    inner = art.panel(screen, panel, text.scale, accent=accent)
    x, y = inner.left + px(22), inner.top + px(18)
    ui.fancy(text, screen, text.fit(title, ui.TITLE, room, True), ui.TITLE, (x, y),
             ui.CHROME_FILL, outline=(8, 12, 30))  # fmt: skip
    y += px(54)
    for line in lines:
        if y + font.get_linesize() > inner.bottom - px(4):
            break
        text.draw(screen, line, ui.BODY, (x, y), ui.TEXT)
        y += line_h
    return panel
