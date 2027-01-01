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
    "- =",
    "1 2",
    "PgUp PgDn",
    "Ctrl+S",
    "Ctrl+Z",
    "Ctrl+Y",
    "Home End",
    "Esc",
    "Tab",
    "F11",
    "F1",
    "F2",
    "F3",
    "Del",
)
SINGLE_KEYS = frozenset("RWTHV3GSLCOAM-=")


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
    """Show or hide every key hint (F1). The pause menu and the screens whose
    keys are the instructions (`always`) keep theirs."""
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
    text.draw(screen, label, ui.CAPTION, (cap.centerx, cap.centery - px(1)), ui.INK, "center")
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
    always: bool = False,
) -> None:
    """Draw a hint line as key caps and labels, vertically centred on pos[1],
    starting at pos[0] (or ending there with align="right"). Hints that do not
    fit in `width` are dropped from the end; if even the first does not fit,
    the line is drawn as plain text, shortened."""
    px = text.px
    if not (always or _hints["visible"]):
        return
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
    screen: pygame.Surface, text: ui.Text, title: str, back: bool = True
) -> pygame.Rect:
    """A slanted orange slab running in from the left edge with a screen's title
    on it, and a back arrow when Esc goes back somewhere. Returns its rect."""
    px = text.px
    x = px(40)
    arrow = px(38) if back else 0
    size = ui.VALUE + 6
    plate = pygame.Rect(0, px(20), x + arrow + text.width(title, size, True) + px(60), px(66))
    slab = pygame.Rect(-px(60), plate.top, plate.w + px(60), plate.h)
    under = slab.move(px(12), px(8))
    art.button(screen, under, art.INK, text.scale, skew=26)
    art.button(screen, slab, art.ORANGE, text.scale, skew=26)
    cy = plate.centery
    if back:
        pts = [(x, cy), (x + px(20), cy - px(14)), (x + px(20), cy + px(14))]
        pygame.draw.polygon(screen, (255, 255, 255), pts)
    ui.fancy(text, screen, title, size, (x + arrow, cy), ui.CHROME_FILL, "midleft")
    return plate


def label(
    screen: pygame.Surface,
    text: ui.Text,
    words: str,
    pos: tuple[int, int],
    color: ui.Color = ui.LABEL,
    anchor: str = "topleft",
) -> pygame.Rect:
    """A small caps heading on a panel ("SCORE", "TIMING")."""
    return text.draw(screen, words.upper(), ui.CAPTION, pos, color, anchor, display=True)


def status_bar(screen: pygame.Surface, text: ui.Text, height: int = 60) -> pygame.Rect:
    """The dark bar along the bottom of a menu screen, with a yellow and orange
    line over it. Returns the bar's rect."""
    px = text.px
    w, h = screen.get_size()
    rect = pygame.Rect(0, h - px(height), w, px(height))
    pygame.draw.rect(screen, (14, 8, 76), rect)
    pygame.draw.rect(screen, art.GOLD, (0, rect.top - px(5), w, px(5)))
    pygame.draw.rect(screen, art.ORANGE, (0, rect.top - px(5), w * 2 // 5, px(5)))
    return rect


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
    veil.fill((8, 6, 44, alpha))
    screen.blit(veil, (0, 0))


def dialog(
    screen: pygame.Surface,
    text: ui.Text,
    question: str,
    detail: str,
    zones: Zones | None = None,
) -> pygame.Rect:
    """A question on a panel over the dimmed screen, with YES (Enter)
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
    """A small slanted button with a key cap and a word: [Enter] YES."""
    px = text.px
    art.button(screen, rect, color, text.scale, lit=lit, skew=12)
    cap = keycap(screen, text, key, (rect.left + px(26), rect.centery))
    ui.fancy(
        text,
        screen,
        word,
        ui.BODY,
        (cap.right + px(12), rect.centery),
        ui.CHROME_FILL,
        "midleft",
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
                    color: ui.Color = ui.TEXT_DIM, always: bool = False) -> int:  # fmt: skip
    """Key hints over as many lines as they need, the first centred on pos[1].
    Returns how many lines were drawn."""
    if not (always or _hints["visible"]):
        return 0
    lines = hint_lines(text, hints, width)
    for i, line in enumerate(lines):
        if align == "center":
            x = pos[0] - hints_width(text, line) // 2
            key_hints(screen, text, line, (x, pos[1] + i * line_h), width, "left", color, always)
        else:
            key_hints(
                screen, text, line, (pos[0], pos[1] + i * line_h), width, align, color, always
            )
    return len(lines)


def list_row(
    screen: pygame.Surface,
    text: ui.Text,
    rect: pygame.Rect,
    chosen: bool,
    color: art.Color = art.BLUE,
) -> int:
    """One row of a list (a setting, a warm-up, a pad): a white card with a
    stripe in `color`, framed in orange when chosen. Returns the x where the
    row's text starts; draw it in `row_ink(chosen)`."""
    px = text.px
    art.card(screen, rect, text.scale, lit=chosen)
    stripe = pygame.Rect(rect.left + px(5), rect.top + px(5), px(7), rect.h - px(10))
    pygame.draw.rect(screen, color, stripe)
    x = rect.left + px(20)
    if chosen:
        cy, size = rect.centery, max(px(8), min(px(11), rect.height // 4))
        pygame.draw.polygon(screen, art.ORANGE, [(x, cy - size), (x + size, cy), (x, cy + size)])
    return x + px(22)


def row_ink(chosen: bool, strong: bool = True) -> ui.Color:
    """The text colour for a list row: `strong` for its name, not for the rest."""
    if chosen:
        return ui.INK_HOT if strong else ui.INK
    return ui.INK if strong else ui.INK_DIM


def screen_frame(
    screen: pygame.Surface,
    text: ui.Text,
    title: str,
    hints: str,
    status: tuple[str, bool] | None = None,
    back: bool = True,
    status_h: int = 56,
    notice: tuple[str, ui.Color] | None = None,
    always: bool = False,
) -> tuple[pygame.Rect, pygame.Rect]:
    """The title plate top left and the status bar along the bottom, with the
    key hints on the right and, given (words, ok), a status light on the left.
    Returns the plate and the room left between them for the screen's content.
    `always` keeps the hints up when F1 has the others hidden.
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
    key_hints(
        screen, text, hints, (bar.right - px(16), bar.centery), hint_room, "right", ui.TEXT, always
    )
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
    """A short notice on a dark plate, placed by its `anchor` at `pos`."""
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
    """A panel with a title and some wrapped words, only as tall as it
    needs to be (up to `rect`'s height). Returns the panel's rect."""
    px = text.px
    frame = px(art.FRAME) + px(20)
    room = rect.width - 2 * frame - px(8)
    font = text.font(ui.BODY)
    line_h = font.get_linesize() + px(4)
    lines = wrap(words, font, room)
    height = min(rect.height, 2 * frame + px(62) + line_h * len(lines) + px(6))
    panel = pygame.Rect(rect.left, rect.top, rect.width, height)
    inner = art.panel(screen, panel, text.scale, accent=accent)
    x, y = inner.left + px(22), inner.top + px(18)
    ui.fancy(text, screen, text.fit(title, ui.VALUE, room, True), ui.VALUE, (x, y),
             ui.CHROME_FILL)  # fmt: skip
    y += px(62)
    for line in lines:
        if y + font.get_linesize() > inner.bottom - px(4):
            break
        text.draw(screen, line, ui.BODY, (x, y), ui.TEXT)
        y += line_h
    return panel
