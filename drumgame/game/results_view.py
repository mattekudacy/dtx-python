"""Draws the end-of-song results from a Report. Layout only: the numbers are
worked out in report.py."""

from __future__ import annotations

import pygame

from drumgame.game import theme, ui
from drumgame.game.judge import HitWindows, Judgement, Stats
from drumgame.game.report import Report

MARGIN = 44
GAP = 64
LANE_NAMES = {
    "crash_l": "Left crash", "hihat": "Hi-hat", "hh_pedal": "Hi-hat pedal", "snare": "Snare",
    "tom_hi": "High tom", "kick": "Kick", "tom_mid": "Mid tom", "tom_floor": "Floor tom",
    "crash_r": "Right crash", "ride": "Ride",
}  # fmt: skip
MAP_CELLS_MAX = 160
PERFECT = ui.JUDGE_COLORS[Judgement.PERFECT]
GOOD = ui.JUDGE_COLORS[Judgement.GOOD]
MISS = ui.JUDGE_COLORS[Judgement.MISS]


def timing_words(mean_ms: float | None, spread_ms: float | None) -> str:
    if mean_ms is None:
        return "No hits to measure"
    side = "late" if mean_ms > 0 else "early"
    head = "On the beat" if abs(mean_ms) < 5 else f"{abs(mean_ms):.0f} ms {side} on average"
    return head if spread_ms is None else f"{head}, spread {spread_ms:.0f} ms"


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
) -> None:
    px = text.px
    w, h = screen.get_size()
    if backdrop is not None and backdrop.size == (w, h):
        backdrop.draw(screen, 0.0)
    else:
        screen.fill(ui.BG)
    left = pygame.Rect(px(MARGIN), px(MARGIN), min(px(340), w // 3), h - px(2 * MARGIN + 190))
    right = pygame.Rect(
        left.right + px(GAP), px(MARGIN), w - left.right - px(GAP + MARGIN), left.height
    )
    hist_h = px(190)
    lanes = pygame.Rect(right.left, right.top + hist_h + px(24), right.width,
                        right.height - hist_h - px(24))  # fmt: skip
    strip = pygame.Rect(px(MARGIN), left.bottom + px(28), w - px(2 * MARGIN), px(150))
    pad = (px(40), px(16))
    hist = pygame.Rect(right.left, right.top, right.width, hist_h)
    for rect, color in (
        (left, theme.PINK), (hist, theme.CYAN), (lanes, theme.CYAN), (strip, theme.PINK),
    ):  # fmt: skip
        theme.neon_card(screen, rect.inflate(*pad), color, px(8), 0.3)
    _draw_summary(screen, text, left, stats, letter, letter_color, report, title)
    _draw_histogram(screen, text, pygame.Rect(right.left, right.top, right.width, hist_h),
                    report, windows)  # fmt: skip
    _draw_lanes(screen, text, lanes, report)
    _draw_miss_map(screen, text, strip, report)
    text.draw(screen, text.fit(hints, ui.CAPTION, w - px(2 * MARGIN)), ui.CAPTION,
              (px(MARGIN), h - px(MARGIN) // 2), ui.TEXT_DIM, "midleft")  # fmt: skip


def _draw_summary(screen, text, r, stats, letter, color, report, title) -> None:
    px = text.px
    y = r.top
    if title:
        text.draw(screen, text.fit(title, ui.BODY, r.width, True), ui.BODY, (r.left, y),
                  theme.TEXT_GLOW, display=True)  # fmt: skip
        y += px(36)
    if stats.total == 0:
        text.draw(screen, "No notes to play", ui.VALUE, (r.left, y))
        note = text.fit("This chart has no notes in the lanes shown.", ui.CAPTION, r.width)
        text.draw(screen, note, ui.CAPTION, (r.left, y + px(60)), ui.TEXT_DIM)
        return
    text.draw(screen, letter, ui.GRADE, (r.left - px(4), y - px(20)), color, display=True)
    y += px(150)
    text.draw(screen, f"{stats.accuracy * 100:.1f}%", ui.VALUE, (r.left, y))
    text.draw(screen, f"{stats.score} points", ui.BODY, (r.left, y + px(54)), ui.TEXT_DIM)
    y += px(104)
    for label, count, c in (
        ("Perfect", stats.perfect, PERFECT),
        ("Good", stats.good, GOOD),
        ("Missed", stats.miss, MISS),
        ("Stray hits", stats.stray, ui.JUDGE_COLORS[Judgement.STRAY]),
    ):
        pygame.draw.rect(
            screen, c, pygame.Rect(r.left, y + px(8), px(6), px(18)), border_radius=px(2)
        )
        text.draw(screen, label, ui.BODY, (r.left + px(18), y), ui.TEXT_DIM)
        text.tabular(screen, str(count), ui.BODY, (r.left + px(220), y), align="right")
        y += px(32)
    text.draw(screen, f"Best combo  {stats.max_combo}", ui.BODY, (r.left, y + px(6)), ui.TEXT_DIM)


def _draw_histogram(screen, text, r, report, windows) -> None:
    px = text.px
    text.draw(screen, "HOW EARLY OR LATE YOU HIT", ui.BODY, r.topleft, theme.CYAN, display=True)
    caption = timing_words(report.mean_ms, report.spread_ms)
    text.draw(screen, text.fit(caption, ui.CAPTION, r.width), ui.CAPTION,
              (r.left, r.top + px(32)), ui.TEXT_DIM)  # fmt: skip
    plot = pygame.Rect(r.left, r.top + px(62), r.width, r.height - px(62) - px(26))
    pygame.draw.rect(screen, ui.TRACK, plot, border_radius=px(4))
    n = len(report.histogram)
    peak = max(report.histogram, default=0)
    slot = plot.width / n
    good_s = report.good_s
    for i, count in enumerate(report.histogram):
        if not count:
            continue
        centre = ((i + 0.5) / n * 2 - 1) * good_s  # this bin's timing, in seconds
        color = PERFECT if abs(centre) <= windows.perfect_s else GOOD
        height = max(px(3), round((plot.height - px(8)) * count / peak))
        bar = pygame.Rect(round(plot.left + i * slot) + 1, plot.bottom - px(4) - height,
                          max(2, round(slot) - 2), height)  # fmt: skip
        pygame.draw.rect(screen, color, bar, border_radius=px(2))
    pygame.draw.line(screen, ui.TEXT_DIM, (plot.centerx, plot.top), (plot.centerx, plot.bottom), 1)
    if report.mean_ms is not None:  # where the average sits
        k = max(-1.0, min(1.0, report.mean_ms / 1000 / good_s))
        x = round(plot.centerx + k * plot.width / 2)
        pygame.draw.polygon(screen, ui.ACCENT, [(x, plot.top + 1), (x - px(6), plot.top - px(8)),
                                                (x + px(6), plot.top - px(8))])  # fmt: skip
    text.draw(screen, "early", ui.CAPTION, (plot.left, plot.bottom + px(4)), ui.TEXT_DIM)
    text.draw(
        screen, "late", ui.CAPTION, (plot.right, plot.bottom + px(4)), ui.TEXT_DIM, "topright"
    )
    text.draw(
        screen,
        "on the beat",
        ui.CAPTION,
        (plot.centerx, plot.bottom + px(4)),
        ui.TEXT_DIM,
        "midtop",
    )


def _draw_lanes(screen, text, r, report) -> None:
    px = text.px
    text.draw(screen, "EACH DRUM", ui.BODY, r.topleft, theme.CYAN, display=True)
    y = r.top + px(38)
    rows = report.lanes
    if not rows:
        return
    row_h = min(px(34), (r.bottom - y) // len(rows))
    name_w, bar_w = px(150), max(px(80), r.width // 3)
    for lane in rows:
        name = LANE_NAMES.get(lane.lane, lane.lane)
        text.draw(screen, text.fit(name, ui.CAPTION, name_w), ui.CAPTION, (r.left, y), ui.TEXT)
        track = pygame.Rect(r.left + name_w, y + px(4), bar_w, px(14))
        pygame.draw.rect(screen, ui.TRACK, track, border_radius=px(3))
        if lane.total:
            fill = track.copy()
            fill.width = round(track.width * lane.hit / lane.total)
            pygame.draw.rect(
                screen, ui.OK if lane.miss == 0 else ui.WARN, fill, border_radius=px(3)
            )
        pct = f"{lane.accuracy * 100:.0f}%" if lane.total else "-"
        text.tabular(screen, pct, ui.CAPTION, (track.right + px(52), y), align="right")
        x = track.right + px(70)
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
            color = ui.WARN if lane.bias else ui.TEXT_DIM
            note = ", ".join(parts)
            text.draw(screen, text.fit(note, ui.CAPTION, r.right - x), ui.CAPTION, (x, y), color)
        y += row_h


def _draw_miss_map(screen, text, r, report) -> None:
    px = text.px
    text.draw(screen, "WHERE YOU MISSED", ui.BODY, r.topleft, theme.PINK, display=True)
    bars = report.bars
    track = pygame.Rect(r.left, r.top + px(38), r.width, px(40))
    pygame.draw.rect(screen, ui.TRACK, track, border_radius=px(4))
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
    for c in range(cells):
        if not totals[c]:
            continue
        ratio = misses[c] / totals[c]
        color = ui.mix(ui.mix(ui.TRACK, GOOD, 0.35), MISS, min(1.0, ratio * 2.5)) if misses[c] \
            else ui.mix(ui.TRACK, GOOD, 0.35)  # fmt: skip
        cell = pygame.Rect(round(track.left + c * cell_w) + 1, track.top + 2,
                           max(2, round(cell_w) - 2), track.height - 4)  # fmt: skip
        pygame.draw.rect(screen, color, cell, border_radius=px(2))
    worst = report.worst_bars(4)
    if worst:
        names = ", ".join(str(b.index + 1) for b in sorted(worst, key=lambda b: b.index))
        line = f"Hardest bars: {names}"
    else:
        line = "No misses"
    text.draw(screen, text.fit(line, ui.CAPTION, r.width), ui.CAPTION,
              (r.left, track.bottom + px(10)), ui.TEXT_DIM)  # fmt: skip
