"""Draws the end-of-song results from a Report. Layout only: the numbers are
worked out in report.py.

A cymbal with the grade on it, the score in big gold digits, accuracy
and the tally on the left; how early or late the hits were and how each drum
went on the right; where the misses were along the bottom, above the keys.
"""

from __future__ import annotations

import math

import pygame

from drumgame.game import art, chrome, theme, ui
from drumgame.game.highway import ICONS
from drumgame.game.judge import HitWindows, Judgement, Stats
from drumgame.game.report import Report
from drumgame.game.song_view import draw_medal

MARGIN = 20
GAP = 12
HEADER_H = 84
STATUS_H = 56
MAP_H = 104
LEFT_W = 452
MEDAL_D = 150
SCORE_DIGITS = 7
LANE_NAMES = {
    "crash_l": "Left crash", "hihat": "Hi-hat", "hh_pedal": "Hi-hat pedal", "snare": "Snare",
    "tom_hi": "High tom", "kick": "Kick", "tom_mid": "Mid tom", "tom_floor": "Floor tom",
    "crash_r": "Right crash", "ride": "Ride",
}  # fmt: skip
MAP_CELLS_MAX = 160
# The reveal, in seconds from when the results appear: the panels fly in, their
# bars fill, then the score counts up centre stage, the grade is stamped beside
# it, and both fly home to their places.
SHOW_AT = 1.0  # the score takes the stage
COUNT_AT, COUNT_S = 1.3, 1.5
STAMP_AT, STAMP_S = 3.0, 0.25
FLY_AT = 4.2
HOME_AT = 4.8  # score and grade are in their panels
FILL_AT, FILL_S = 4.9, 1.2  # only then do the bars move
REVEAL_END = 6.2
SPARKS = ((-0.62, -0.45, 46), (0.66, -0.38, 58), (0.52, 0.52, 34), (-0.5, 0.55, 40))
PERFECT = ui.JUDGE_COLORS[Judgement.PERFECT]
GOOD = ui.JUDGE_COLORS[Judgement.GOOD]
MISS = ui.JUDGE_COLORS[Judgement.MISS]
HUD_FRAME = 8


def timing_words(mean_ms: float | None, spread_ms: float | None) -> str:
    if mean_ms is None:
        return "No hits to measure"
    side = "late" if mean_ms > 0 else "early"
    head = "On the beat" if abs(mean_ms) < 5 else f"{abs(mean_ms):.0f} ms {side} on average"
    return head if spread_ms is None else f"{head}, spread {spread_ms:.0f} ms"


def _box(screen: pygame.Surface, text: ui.Text, rect: pygame.Rect, title: str = "",
         accent: art.Color | None = None) -> pygame.Rect:  # fmt: skip
    """A panel with an optional heading. Returns the room left inside it."""
    px = text.px
    inner = art.panel(screen, rect, text.scale, frame=HUD_FRAME, accent=accent)
    inner = inner.inflate(-px(12), -px(10))
    if title:
        chrome.label(screen, text, title, inner.topleft)
        inner = pygame.Rect(inner.left, inner.top + px(30), inner.width, inner.height - px(30))
    return inner


def draw_results(
    screen: pygame.Surface,
    text: ui.Text,
    report: Report,
    stats: Stats,
    letter: str,
    letter_color: ui.Color,
    windows: HitWindows,
    hints: str,
    title: str = "",
    backdrop: theme.Backdrop | None = None,
    t: float | None = None,
    still: dict | None = None,
) -> None:
    """`t` is seconds since the results appeared, for the reveal; None draws
    them finished and still. While the score holds the stage the page under its
    veil is drawn once and kept in `still`."""
    px = text.px
    w, h = screen.get_size()
    held = t is not None and still is not None and SHOW_AT + 0.3 <= t < FLY_AT
    if held and still is not None and (w, h) in still:
        page, slots = still[(w, h)]
        screen.blit(page, (0, 0))
        _draw_showcase(screen, text, stats, letter, letter_color, slots, t or 0.0)
        return
    if backdrop is not None and backdrop.size == (w, h):
        backdrop.draw(screen, t or 0.0)
    else:
        screen.fill(ui.BG)
    m, gap = px(MARGIN), px(GAP)

    def late(delay: float) -> float:
        """How far a piece that arrives after `delay` still has to travel, 1 to 0."""
        return 0.0 if t is None else 1.0 - ui.ease_out((t - delay) / 0.45)

    fill = 1.0 if t is None else ui.ease_out((t - FILL_AT) / FILL_S)
    header = pygame.Rect(m, m, w - 2 * m, px(HEADER_H))
    _draw_header(screen, text, header.move(0, -round(late(0.0) * px(HEADER_H + 40))), stats, title)

    status = chrome.status_bar(screen, text, STATUS_H)
    chrome.key_hints(screen, text, hints, (status.right - px(16), status.centery),
                     status.width - px(32), "right", ui.TEXT)  # fmt: skip

    bottom = h - px(STATUS_H) - gap
    strip = pygame.Rect(m, bottom - px(MAP_H), w - 2 * m, px(MAP_H))
    top = m + px(HEADER_H) + gap
    body_h = strip.top - gap - top
    left = pygame.Rect(m, top, min(px(LEFT_W), (w - 2 * m) * 2 // 5), body_h)
    right = pygame.Rect(left.right + gap, top, w - m - left.right - gap, body_h)
    revealed = t is None or t >= HOME_AT or not stats.total
    slots = _draw_summary(screen, text, left.move(-round(late(0.1) * w), 0), stats, letter,
                          letter_color, revealed, fill)  # fmt: skip
    hist_h = max(px(150), min(px(200), right.height * 2 // 5))
    hist = pygame.Rect(right.left, right.top, right.width, hist_h)
    _draw_histogram(screen, text, hist.move(round(late(0.2) * w), 0), report, windows, fill)
    lanes = pygame.Rect(
        right.left, hist.bottom + gap, right.width, right.bottom - hist.bottom - gap
    )
    _draw_lanes(screen, text, lanes.move(round(late(0.32) * w), 0), report, fill)
    _draw_miss_map(screen, text, strip.move(0, round(late(0.44) * h // 2)), report, fill)
    if t is None or slots is None:
        return
    if held and still is not None:
        still[(w, h)] = (screen.copy(), slots)
    if SHOW_AT <= t < HOME_AT:
        _draw_showcase(screen, text, stats, letter, letter_color, slots, t)
    elif t >= REVEAL_END:  # the medal keeps twinkling, so the page is never dead
        _twinkle(screen, text, slots["medal"], slots["d"], t)


def _twinkle(screen: pygame.Surface, text: ui.Text, center: tuple[int, int], d: int,
             t: float) -> None:  # fmt: skip
    for i, (dx, dy, size) in enumerate(SPARKS):
        pulse = max(0.0, math.sin(t * 2.6 + i * 1.9))
        side = round(text.px(size) * 0.7 * pulse)
        if side >= 4:
            spark = art.icon_surface("sparkle", side, side, art.WHITE)
            screen.blit(spark, spark.get_rect(center=(center[0] + dx * d, center[1] + dy * d)))


def _score_text(score: int) -> tuple[str, int]:
    """The score padded to SCORE_DIGITS, and how many leading characters are padding."""
    shown = str(score).rjust(SCORE_DIGITS, "0")
    return shown, len(shown) - len(str(score)) if score else len(shown) - 1


def _score_picture(text: ui.Text, score: int, size: int) -> pygame.Surface:
    shown, faint = _score_text(score)
    pad = text.px(20)
    font = text.font(size, True)
    cell = max(font.size(d)[0] for d in "0123456789")  # digits sit in equal cells
    box = (cell * len(shown) + 2 * pad, font.get_height() + 2 * pad)
    surf = pygame.Surface(box, pygame.SRCALPHA)
    ui.fancy(text, surf, shown, size, (box[0] // 2, box[1] // 2), ui.CHROME_FILL, "center",
             tabular=True, faint=faint, outline=ui.WELL)  # fmt: skip
    return surf


def _medal_picture(text: ui.Text, d: int, letter: str) -> pygame.Surface:
    surf = pygame.Surface((d + 8, d + 8), pygame.SRCALPHA)
    draw_medal(surf, text, (d // 2 + 4, d // 2 + 4), d, letter)
    return surf


def _scaled(surf: pygame.Surface, k: float) -> pygame.Surface:
    w, h = surf.get_size()
    return pygame.transform.smoothscale(surf, (max(1, round(w * k)), max(1, round(h * k))))


def _draw_showcase(screen: pygame.Surface, text: ui.Text, stats: Stats, letter: str,
                   color: ui.Color, slots: dict, t: float) -> None:  # fmt: skip
    """The score counting up across the middle of the screen, then the grade
    slammed down beside it, then both shrinking into their panels."""
    px = text.px
    w, h = screen.get_size()
    cy = h // 2
    home = ui.ease_out((t - FLY_AT) / (HOME_AT - FLY_AT))  # 0 centre stage, 1 in place
    arrive = ui.ease_out((t - SHOW_AT) / 0.3)
    veil = pygame.Surface((w, h))
    veil.fill(theme.NIGHT)
    veil.set_alpha(round(175 * arrive * (1 - home)))
    screen.blit(veil, (0, 0))
    band_h = round(px(300) * (1 - home))  # they thin away as the score goes home
    if band_h > px(40):
        _bands(screen, text, cy, band_h, round((w + px(90)) * (1 - arrive)))

    big = 130
    while big > ui.VALUE and text.width("0" * SCORE_DIGITS, big, True) > w * 0.55:
        big -= 6
    counted = max(0.0, min(1.0, (t - COUNT_AT) / COUNT_S))
    score = round(stats.score * ui.ease_out(counted))
    d = px(230)
    stage_x = w // 2 + d // 2
    medal_stage = (stage_x - text.width("0" * SCORE_DIGITS, big, True) // 2 - d * 2 // 3, cy)

    def between(a: tuple[float, float], b: tuple[float, float]) -> tuple[int, int]:
        return round(a[0] + (b[0] - a[0]) * home), round(a[1] + (b[1] - a[1]) * home)

    # the number jumps as it lands on the total
    since = t - (COUNT_AT + COUNT_S)
    pop = 0.16 * max(0.0, 1 - since / 0.3) if since >= 0 else 0.0
    picture = _score_picture(text, score, big)
    k = 1 + pop + (slots["score_size"] / big - 1) * home
    picture = _scaled(picture, k)
    screen.blit(picture, picture.get_rect(center=between((stage_x, cy - px(20)), slots["score"])))
    if home < 0.3 and arrive > 0.8:
        label = (stage_x, cy - px(112))
        ui.fancy(text, screen, "TOTAL SCORE", ui.TITLE, label, ui.GOLD_FILL, "center")
        if since >= 0:
            accuracy = f"{stats.accuracy * 100:.1f}% ACCURACY"
            ui.fancy(text, screen, accuracy, ui.TITLE, (stage_x, cy + px(72)), anchor="center")

    if t < STAMP_AT:
        return
    fall = min(1.0, (t - STAMP_AT) / STAMP_S)
    medal = _medal_picture(text, d, letter)
    size = 1 + 2.2 * (1 - fall) ** 2 + (slots["d"] / d - 1) * home
    medal = _scaled(medal, size)
    medal.set_alpha(round(255 * min(1.0, fall * 1.6)))
    at = between(medal_stage, slots["medal"])
    landed = t - STAMP_AT - STAMP_S
    if 0 <= landed < 0.5:  # the shockwave
        ring = round(d // 2 + landed * px(520))
        width = max(1, round(px(16) * (1 - landed / 0.5)))
        pygame.draw.circle(screen, theme.WHITE, at, ring, width)
    screen.blit(medal, medal.get_rect(center=at))
    if landed >= 0 and home < 0.3:
        rank = f"{letter} RANK"
        below = (at[0], at[1] + d // 2 + px(34))
        ui.fancy(text, screen, rank, ui.VALUE, below, ui.fill_from(color), "center")
        _twinkle(screen, text, at, d, t * 2)


def _draw_header(screen: pygame.Surface, text: ui.Text, r: pygame.Rect, stats: Stats,
                 title: str) -> None:  # fmt: skip
    """STAGE CLEAR on an orange slab from the left edge, the song on a white card."""
    px = text.px
    words = "STAGE CLEAR" if stats.total else "NO NOTES"
    size = 60
    slab = pygame.Rect(-px(60), r.top, text.width(words, size, True) + px(150), r.height - px(8))
    art.button(screen, slab.move(px(12), px(8)), art.INK, text.scale, skew=30)
    art.button(screen, slab, art.ORANGE, text.scale, skew=30)
    ui.fancy(text, screen, words, size, (px(34), slab.centery), ui.CHROME_FILL, "midleft")
    room = r.right - slab.right - px(30)
    if not title or room < px(160):
        return
    card = pygame.Rect(0, 0, min(px(620), room), px(56))
    card.midright = (r.right, slab.centery)
    art.card(screen, card, text.scale)
    name = text.fit(title, ui.TITLE, card.width - px(40), True)
    text.draw(screen, name, ui.TITLE, card.center, ui.INK, "center", display=True)


def _draw_summary(screen: pygame.Surface, text: ui.Text, r: pygame.Rect, stats: Stats,
                  letter: str, color: ui.Color, revealed: bool,
                  grown: float) -> dict | None:  # fmt: skip
    """Medal, score and accuracy, then the tally (its numbers `grown` 0 to 1).
    Until `revealed` the grade, score and accuracy are blank. Returns where
    those three belong, or None with nothing to show."""
    px, gap = text.px, text.px(GAP)
    if stats.total == 0:
        inner = _box(screen, text, r)
        text.draw(screen, "No notes to play", ui.VALUE, inner.topleft, display=True)
        note = text.fit("This chart has no notes in the lanes shown.", ui.CAPTION, inner.width)
        text.draw(screen, note, ui.CAPTION, (inner.left, inner.top + px(60)), ui.TEXT_DIM)
        return None
    d = min(px(MEDAL_D), r.width * 2 // 5)
    score_h, acc_h = px(102), px(94)
    medal_x = r.left + d // 2
    medal_at = (medal_x, r.top + d // 2 + px(4))
    draw_medal(screen, text, medal_at, d, letter if revealed else "-")
    if revealed:
        rank = f"{letter} RANK"
        ui.fancy(text, screen, rank, ui.TITLE, (medal_x, r.top + d + px(26)), ui.fill_from(color),
                 "center")  # fmt: skip

    panels_x = r.left + d + gap
    score_r = pygame.Rect(panels_x, r.top, r.right - panels_x, score_h)
    inner = _box(screen, text, score_r)
    chrome.label(screen, text, "TOTAL SCORE", inner.topleft)
    score, faint = _score_text(stats.score)
    size = ui.VALUE + 8
    while size > ui.BODY and text.width(score, size, True) > inner.width - px(24):
        size -= 4
    well = pygame.Rect(inner.left, inner.top + px(26), inner.width, inner.height - px(26))
    art.well(screen, well, text.scale)
    score_at = (well.right - px(10) - text.width(score, size, True) // 2, well.centery)
    if revealed:
        ui.fancy(text, screen, score, size, (well.right - px(10), well.centery), ui.CHROME_FILL,
                 "midright", tabular=True, faint=faint, outline=ui.WELL)  # fmt: skip
    slots = {"medal": medal_at, "d": d, "score": score_at, "score_size": size}

    acc_r = pygame.Rect(panels_x, score_r.bottom + gap, score_r.width, acc_h)
    inner = _box(screen, text, acc_r)
    chrome.label(screen, text, "ACCURACY", inner.topleft)
    well = pygame.Rect(inner.left, inner.top + px(26), inner.width, inner.height - px(26))
    art.well(screen, well, text.scale)
    accuracy = f"{stats.accuracy * 100:.1f}%" if revealed else "--"
    ui.fancy(text, screen, accuracy, ui.VALUE, (well.right - px(10), well.centery),
             anchor="midright", outline=ui.WELL)  # fmt: skip

    tally_top = max(acc_r.bottom, r.top + d + px(44)) + gap
    tally = pygame.Rect(r.left, tally_top, r.width, r.bottom - tally_top)
    if tally.height < px(80):
        return slots
    inner = _box(screen, text, tally)
    rows = (
        ("PERFECT", stats.perfect, PERFECT),
        ("GOOD", stats.good, GOOD),
        ("MISSED", stats.miss, MISS),
        ("STRAY", stats.stray, ui.JUDGE_COLORS[Judgement.STRAY]),
        ("MAX COMBO", stats.max_combo, ui.TEXT),
    )
    row_h = min(px(40), inner.height // len(rows))
    size = ui.TITLE if row_h >= px(36) else ui.BODY
    for i, (name, count, c) in enumerate(rows):
        cy = inner.top + row_h * i + row_h // 2
        if cy + row_h // 2 > inner.bottom + px(4):
            break
        text.draw(screen, name, size, (inner.left + px(6), cy), c, "midleft", display=True)
        number = theme.GOLD if name == "MAX COMBO" else c
        shown = str(round(count * grown))
        text.draw(screen, shown, size, (inner.right - px(6), cy), number, "midright", display=True)
        if i < len(rows) - 1:
            y = inner.top + row_h * (i + 1)
            pygame.draw.line(screen, (84, 74, 236), (inner.left, y), (inner.right, y), 1)
    return slots


def _draw_histogram(screen: pygame.Surface, text: ui.Text, r: pygame.Rect, report: Report,
                    windows: HitWindows, grown: float = 1.0) -> None:  # fmt: skip
    px = text.px
    inner = _box(screen, text, r, "HOW EARLY OR LATE YOU HIT")
    caption = text.fit(timing_words(report.mean_ms, report.spread_ms), ui.CAPTION, inner.width // 2)
    text.draw(screen, caption, ui.CAPTION, (inner.right, inner.top - px(30)), ui.TEXT, "topright")
    plot = pygame.Rect(inner.left, inner.top + px(8), inner.width, inner.height - px(8) - px(26))
    pygame.draw.rect(screen, ui.TRACK, plot, border_radius=px(4))
    n = len(report.histogram)
    peak = max(report.histogram, default=0)
    slot = plot.width / max(1, n)
    good_s = report.good_s
    for i, count in enumerate(report.histogram):
        if not count:
            continue
        centre = ((i + 0.5) / n * 2 - 1) * good_s  # this bin's timing, in seconds
        color = PERFECT if abs(centre) <= windows.perfect_s else GOOD
        rise = ui.ease_out(grown * 1.6 - 0.6 * i / n)  # the bars rise left to right
        height = max(px(3), round((plot.height - px(8)) * count / peak * rise))
        bar = pygame.Rect(round(plot.left + i * slot) + 1, plot.bottom - px(4) - height,
                          max(2, round(slot) - 2), height)  # fmt: skip
        pygame.draw.rect(screen, color, bar, border_radius=px(2))
        pygame.draw.line(screen, art.shade(color, 0.6), bar.topleft, (bar.right - 1, bar.top))
    pygame.draw.line(screen, ui.TEXT, (plot.centerx, plot.top), (plot.centerx, plot.bottom), 1)
    if report.mean_ms is not None:  # where the average sits
        k = max(-1.0, min(1.0, report.mean_ms / 1000 / good_s))
        x = round(plot.centerx + k * plot.width / 2)
        pygame.draw.polygon(screen, ui.ACCENT, [(x, plot.top + px(9)), (x - px(6), plot.top + 1),
                                                (x + px(6), plot.top + 1)])  # fmt: skip
    y = plot.bottom + px(2)
    text.draw(screen, "early", ui.CAPTION, (plot.left, y), ui.TEXT_DIM)
    text.draw(screen, "late", ui.CAPTION, (plot.right, y), ui.TEXT_DIM, "topright")
    text.draw(screen, "on the beat", ui.CAPTION, (plot.centerx, y), ui.TEXT_DIM, "midtop")


def _draw_lanes(screen: pygame.Surface, text: ui.Text, r: pygame.Rect, report: Report,
                grown: float = 1.0) -> None:  # fmt: skip
    """One row per drum: its icon, name, a bar of notes hit and what went wrong."""
    px = text.px
    inner = _box(screen, text, r, "EACH DRUM")
    rows = report.lanes
    if not rows:
        return
    row_h = min(px(34), inner.height // len(rows))
    icon_d = max(px(14), min(px(28), row_h - px(4)))
    name_w = px(132)
    note_w = min(px(260), inner.width // 3)
    bar_x = inner.left + icon_d + px(8) + name_w
    bar_w = max(px(60), inner.right - note_w - px(64) - bar_x)
    for i, lane in enumerate(rows):
        cy = inner.top + i * row_h + row_h // 2
        if cy + px(10) > inner.bottom + px(6):
            break  # a very short window: the rest would not be readable
        color = ui.LANE_COLORS.get(lane.lane, ui.TEXT)
        if lane.lane in ICONS:
            icon = art.icon_surface(ICONS[lane.lane], icon_d, icon_d, color)
            screen.blit(icon, icon.get_rect(center=(inner.left + icon_d // 2, cy)))
        name = text.fit(LANE_NAMES.get(lane.lane, lane.lane), ui.CAPTION, name_w - px(6))
        text.draw(screen, name, ui.CAPTION, (inner.left + icon_d + px(8), cy), ui.TEXT, "midleft")
        track = pygame.Rect(bar_x, cy - px(7), bar_w, px(14))
        pygame.draw.rect(screen, ui.TRACK, track, border_radius=px(4))
        if lane.total:
            fill = track.copy()
            k = ui.ease_out(grown * 1.5 - 0.5 * i / len(rows))  # one drum after another
            fill.width = round(track.width * lane.hit / lane.total * k)
            if fill.width:
                pygame.draw.rect(screen, color, fill, border_radius=px(4))
                pygame.draw.line(screen, art.shade(color, 0.6), (fill.left + px(3), fill.top + 1),
                                 (fill.right - px(4), fill.top + 1))  # fmt: skip
        pct = f"{lane.accuracy * 100 * grown:.0f}%" if lane.total else "-"
        text.tabular(screen, pct, ui.CAPTION, (track.right + px(56), cy - px(12)), align="right")
        x = track.right + px(66)
        parts = []
        if lane.bias:
            parts.append(f"{abs(lane.mean_ms or 0):.0f} ms {lane.bias}")
        if lane.miss:
            parts.append(f"{lane.miss} missed")
        if lane.stray:
            parts.append(
                f"{lane.stray} stray" if lane.total else f"{lane.stray} stray, none to play"
            )
        if parts:
            note = text.fit(", ".join(parts), ui.CAPTION, inner.right - x)
            text.draw(screen, note, ui.CAPTION, (x, cy), ui.WARN if lane.bias else ui.TEXT_DIM,
                      "midleft")  # fmt: skip


def _draw_miss_map(screen: pygame.Surface, text: ui.Text, r: pygame.Rect, report: Report,
                   grown: float = 1.0) -> None:  # fmt: skip
    px = text.px
    inner = _box(screen, text, r, "WHERE YOU MISSED")
    worst = report.worst_bars(4)
    if worst:
        names = ", ".join(str(b.index + 1) for b in sorted(worst, key=lambda b: b.index))
        line = f"Hardest bars: {names}"
    else:
        line = "No misses" if report.bars else "No bars to show"
    text.draw(screen, text.fit(line, ui.CAPTION, inner.width // 2), ui.CAPTION,
              (inner.right, inner.top - px(30)), ui.TEXT, "topright")  # fmt: skip
    track = pygame.Rect(
        inner.left, inner.top + px(4), inner.width, max(px(14), inner.height - px(8))
    )
    pygame.draw.rect(screen, ui.TRACK, track, border_radius=px(4))
    bars = report.bars
    if not bars:
        return
    last = bars[-1].index + 1
    cells = max(1, min(last, MAP_CELLS_MAX, track.width // px(5)))
    totals, misses = [0] * cells, [0] * cells
    for b in bars:
        c = min(cells - 1, b.index * cells // last)
        totals[c] += b.total
        misses[c] += b.miss
    cell_w = track.width / cells
    clean = ui.mix(ui.TRACK, GOOD, 0.55)
    for c in range(round(cells * grown)):
        if not totals[c]:
            continue
        ratio = misses[c] / totals[c]
        color = ui.mix(clean, MISS, min(1.0, 0.35 + ratio * 2.5)) if misses[c] else clean
        cell = pygame.Rect(round(track.left + c * cell_w) + 1, track.top + 2,
                           max(2, round(cell_w) - 2), track.height - 4)  # fmt: skip
        pygame.draw.rect(screen, color, cell, border_radius=px(2))


BANNER_IN_S = 0.4  # how long the window takes to settle


def _bands(screen: pygame.Surface, text: ui.Text, cy: int, band_h: int, away: int) -> None:
    """Slanted bands right across the screen at `cy`, pushed `away` pixels off
    to both sides."""
    px = text.px
    w, lean = screen.get_width(), px(90)

    def band(dy: int, height: int, color: ui.Color, shift: int) -> None:
        y0, y1 = cy + dy - height // 2, cy + dy + height // 2
        pygame.draw.polygon(
            screen,
            color,
            [
                (shift, y0 + lean // 2),
                (shift + w, y0 - lean // 2),
                (shift + w, y1 - lean // 2),
                (shift, y1 + lean // 2),
            ],
        )

    band(px(26), band_h, art.INK, away)
    band(-px(14), band_h, art.GOLD, -away)
    band(0, band_h - px(4), art.ORANGE, away)
    band(0, band_h - px(28), theme.COBALT, -away)


def draw_stage_clear(
    screen: pygame.Surface, text: ui.Text, title: str, t: float, still: bool = False
) -> None:
    """STAGE CLEAR on slanted bands right across the dimmed screen. `t` is
    seconds since it appeared: the bands shoot in from both sides, then the
    words land. With `still` it is simply there, with no motion."""
    px = text.px
    w, h = screen.get_size()
    veil = pygame.Surface((w, h))
    veil.fill(theme.NIGHT)
    veil.set_alpha(150)
    screen.blit(veil, (0, 0))
    k = 1.0 if still else ui.ease_out(t / BANNER_IN_S)
    cy, band_h = h // 2, px(230)
    _bands(screen, text, cy, band_h, round((w + px(90)) * (1 - k)))
    if k > 0.6:
        size = ui.GRADE + 30
        while size > ui.VALUE and text.width("STAGE CLEAR", size, True) > w - px(160):
            size -= 6
        ui.fancy(text, screen, "STAGE CLEAR", size, (w // 2, cy - px(12)), anchor="center")
        if title:
            shown = text.fit(title, ui.TITLE, w // 2, True)
            card = pygame.Rect(0, 0, text.width(shown, ui.TITLE, True) + px(60), px(50))
            card.center = (w // 2, cy + band_h // 2 + px(6))
            art.card(screen, card, text.scale)
            text.draw(screen, shown, ui.TITLE, card.center, ui.INK, "center", display=True)
    for i, (x, dy, d) in enumerate(((0.12, -70, 64), (0.88, -84, 78), (0.8, 74, 44),
                                    (0.18, 70, 50))):  # fmt: skip
        pulse = 1.0 if still else 0.75 + 0.25 * math.sin(t * 5 + i * 1.7)
        side = max(8, round(px(d) * pulse * k))
        spark = art.icon_surface("sparkle", side, side, art.WHITE)
        screen.blit(spark, spark.get_rect(center=(round(x * w), cy + px(dy))))


FAIL_IN_S = 0.5  # how long the STAGE FAILED words take to drop in
FAIL_RED = (150, 12, 40)
FAIL_FILL: ui.Stops = ((0.0, (255, 190, 190)), (0.35, (255, 96, 96)), (0.62, (236, 40, 56)),
                       (0.64, (196, 16, 44)), (1.0, (150, 8, 40)))  # fmt: skip


def draw_stage_failed(
    screen: pygame.Surface,
    text: ui.Text,
    title: str,
    reached: float,
    t: float,
    hints: str,
    still: bool = False,
) -> None:
    """STAGE FAILED over the stopped song: the stage goes dark red, the words drop
    in and shake it, and a bar shows how far through the song (`reached`, 0..1)
    you got. `t` is seconds since it failed; with `still` nothing moves."""
    px = text.px
    w, h = screen.get_size()
    k = 1.0 if still else min(1.0, t / FAIL_IN_S)
    veil = pygame.Surface((w, h))
    veil.fill((44, 0, 18))
    veil.set_alpha(round(205 * k))
    screen.blit(veil, (0, 0))

    landed = t - FAIL_IN_S
    shake = 0
    if not still and 0 <= landed < 0.45:
        shake = round(px(16) * (1 - landed / 0.45) * math.sin(landed * 60))
    cy, lean = h // 2 - px(40) + shake, px(70)
    for height, color in ((px(250), art.INK), (px(214), FAIL_RED), (px(184), (24, 6, 40))):
        pygame.draw.polygon(
            screen,
            color,
            [(0, cy - height // 2 - lean // 2), (w, cy - height // 2 + lean // 2),
             (w, cy + height // 2 + lean // 2), (0, cy + height // 2 - lean // 2)],
        )  # fmt: skip

    size = ui.GRADE + 30
    while size > ui.VALUE and text.width("STAGE FAILED", size, True) > w - px(160):
        size -= 6
    drop = 0 if still else round((1 - k * k) * (cy + px(200)))
    ui.fancy(text, screen, "STAGE FAILED", size, (w // 2, cy - drop), FAIL_FILL, "center")
    if not still and t < FAIL_IN_S + 0.2:
        return

    card = pygame.Rect(0, 0, min(px(640), w - px(60)), px(112))
    card.midtop = (w // 2, cy + px(170))
    art.plate(screen, card, text.scale, edge=FAIL_RED)
    room = card.width - px(48)
    text.draw(screen, text.fit(title, ui.BODY + 2, room, True), ui.BODY + 2,
              (card.centerx, card.top + px(26)), ui.TEXT, "center", display=True)  # fmt: skip
    bar = pygame.Rect(card.left + px(24), card.top + px(50), room, px(16))
    pygame.draw.rect(screen, ui.TRACK, bar)
    done = round(bar.w * max(0.0, min(1.0, reached)))
    pygame.draw.rect(screen, art.ORANGE, (bar.left, bar.top, done, bar.h))
    text.draw(screen, f"You reached {reached * 100:.0f}% of the song", ui.CAPTION,
              (card.centerx, card.top + px(90)), ui.TEXT_DIM, "center")  # fmt: skip
    chrome.key_hints_block(screen, text, hints, (w // 2, card.bottom + px(36)), card.width,
                           px(36), "center", ui.TEXT, always=True)  # fmt: skip
