"""Put a warm-up together: one tempo, then the exercises to play in a row."""

from __future__ import annotations

import time

import pygame

from drumgame.chart.warmups import (
    EXERCISES,
    GROUPS,
    MAX_BPM,
    MIN_BPM,
    Exercise,
    clamp_bpm,
    set_seconds,
)
from drumgame.config import Config
from drumgame.game import art, chrome, pads, theme, ui
from drumgame.game.lesson import Lesson
from drumgame.game.screens.base import Screen

START_BPM = 80
LIST_W = 580
TEMPO_H = 64
TAB_H = 40
ROW_H = 48
MIN_ROW_H = 36  # smaller than this and the list scrolls instead
FOOT_H = 100  # the summary and the buttons under the list
GAP = 8
SLIDE = 14  # how far the highlighted row moves in

Choice = tuple[tuple[str, ...], int]  # the exercises in order, and the tempo


def minutes(seconds: float) -> str:
    whole = round(seconds)
    return f"{whole // 60}:{whole % 60:02d}"


class WarmupScreen(Screen):
    pad_keys = pads.DRILL_KEYS
    background_music = True

    def __init__(self, screen: pygame.Surface, config: Config) -> None:
        self.group = 0
        self.row = 0
        self._top = 0  # the first row of the group that is in view
        self.bpm = START_BPM  # one for the whole set
        self.checked: list[str] = []  # in the order they were checked, which they play in
        self.title, self.note = "WARM-UPS", ""
        self.once = False  # leave after one set, not back to the list
        self.quit_requested = False
        self._sliding = False  # the mouse is holding the tempo slider
        super().__init__(screen, config)

    def arrange(self) -> None:
        self.backdrop = theme.Backdrop(self.screen.get_size())
        self.lesson = Lesson(self.text, self.config.reduce_motion)

    @property
    def listed(self) -> list[Exercise]:
        """The exercises of the group on screen."""
        return [e for e in EXERCISES if e.group == GROUPS[self.group]]

    @property
    def exercise(self) -> Exercise:
        return self.listed[self.row]

    def show_group(self, group: int) -> None:
        self.group, self.row = group % len(GROUPS), 0
        self.sounds.move()

    def move(self, delta: int) -> None:
        self.row = (self.row + delta) % len(self.listed)
        self.sounds.move()

    def set_bpm(self, bpm: float) -> None:
        bpm = clamp_bpm(bpm)
        if bpm != self.bpm:
            self.bpm = bpm
            self.sounds.move()

    def choose(self, names: tuple[str, ...], bpm: int) -> None:
        """Start with `names` checked at `bpm`, and the first of them on screen."""
        self.checked, self.bpm = list(names), bpm
        first = next(e for e in EXERCISES if e.name == names[0])
        self.group = GROUPS.index(first.group)
        self.row = self.listed.index(first)

    def toggle(self) -> None:
        """Check the highlighted exercise, last in the order, or uncheck it."""
        name = self.exercise.name
        if name in self.checked:
            self.checked.remove(name)
        else:
            self.checked.append(name)
        self.sounds.move()

    def clear(self) -> None:
        if self.checked:
            self.checked.clear()
            self.sounds.back()

    def choice(self) -> Choice:
        """What would be played now: everything checked, or else the highlighted one."""
        return tuple(self.checked) or (self.exercise.name,), self.bpm

    # -- running -------------------------------------------------------------

    def run(self, max_seconds: float | None = None) -> Choice | None:
        """Show the list until the player starts (what to play) or leaves."""
        clock = pygame.time.Clock()
        started = time.perf_counter()
        pygame.key.set_repeat(350, 45)
        self._sliding = False
        result = None
        try:
            running = True
            while running:
                wall = time.perf_counter()
                for event in pygame.event.get():
                    if event.type == pygame.QUIT:
                        self.quit_requested = True
                        running = False
                    elif self.system_event(event):
                        pass
                    else:
                        done = (
                            self._key(event) if event.type == pygame.KEYDOWN else self._mouse(event)
                        )
                        if done == "start":
                            result = self.choice()
                            running = False
                            self.sounds.select()
                        elif done == "back":
                            running = False
                            self.sounds.back()
                self.draw(wall)
                self.present()
                clock.tick(60)
                if max_seconds is not None and wall - started >= max_seconds:
                    running = False
        finally:
            pygame.key.set_repeat()
        return result

    def _key(self, event: pygame.event.Event) -> str:
        """Act on a key press. Returns "start" or "back" when it ends the screen."""
        key, shift = event.key, event.mod & pygame.KMOD_SHIFT
        if key == pygame.K_ESCAPE:
            return "back"
        if key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            return "start"
        if key == pygame.K_TAB:
            self.show_group(self.group + (-1 if shift else 1))
        elif key == pygame.K_UP:
            self.move(-1)
        elif key == pygame.K_DOWN:
            self.move(1)
        elif key == pygame.K_LEFT:
            self.set_bpm(self.bpm - (10 if shift else 1))
        elif key == pygame.K_RIGHT:
            self.set_bpm(self.bpm + (10 if shift else 1))
        elif key == pygame.K_SPACE:
            self.toggle()
        elif key == pygame.K_c:
            self.clear()
        return ""

    def _mouse(self, event: pygame.event.Event) -> str:
        """The same for the mouse."""
        if event.type == pygame.MOUSEMOTION:
            if self._sliding:
                self._slide_to(event.pos[0])
                return ""
            tag = self.hover(event)
            if isinstance(tag, tuple) and tag[0] == "row" and tag[1] != self.row:
                self.row = tag[1]
                self.sounds.move()
        elif event.type == pygame.MOUSEBUTTONUP:
            self._sliding = False
        elif event.type == pygame.MOUSEWHEEL and event.y:
            over = self.zones.at(pygame.mouse.get_pos())
            if over == "slider" or (isinstance(over, tuple) and over[0] == "bpm"):
                self.set_bpm(self.bpm + (1 if event.y > 0 else -1))
            else:
                self.move(-1 if event.y > 0 else 1)
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 3:
            return "back"
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            tag = self.hover(event)
            if tag in ("back", "start"):
                return str(tag)
            if tag == "clear":
                self.clear()
            elif tag == "slider":
                self._sliding = True
                self._slide_to(event.pos[0])
            elif isinstance(tag, tuple):
                kind, value = tag
                if kind == "group":
                    self.show_group(value)
                elif kind == "bpm":
                    self.set_bpm(self.bpm + value)
                elif kind == "row":
                    self.row = value
                    self.toggle()
        return ""

    def _slide_to(self, x: int) -> None:
        zone = self.zones.find("slider")
        if zone is not None:
            track = zone.inflate(-self.px(20), 0)
            share = (x - track.left) / max(1, track.width)
            self.set_bpm(MIN_BPM + share * (MAX_BPM - MIN_BPM))

    # -- drawing -------------------------------------------------------------

    def _draw_tempo(self, rect: pygame.Rect) -> None:
        """The tempo of the whole set: a number between two arrows, and a slider."""
        screen, text, px = self.screen, self.text, self.px
        art.plate(screen, rect, text.scale, edge=art.GOLD)
        name = chrome.label(screen, text, "Tempo", (rect.left + px(18), rect.centery),
                            anchor="midleft")  # fmt: skip
        number = pygame.Rect(name.right + px(44), rect.top, px(140), rect.h)
        ui.fancy(text, screen, str(self.bpm), ui.VALUE + 6, (number.left + px(44), rect.centery),
                 ui.GOLD_FILL, "center", tabular=True)  # fmt: skip
        text.draw(screen, "BPM", ui.CAPTION, (number.right, rect.centery), ui.TEXT, "midright",
                  display=True)  # fmt: skip
        for x, way in ((number.left - px(16), -1), (number.right + px(22), 1)):
            d, cy = px(11), rect.centery
            pygame.draw.polygon(
                screen,
                art.ORANGE,
                [(x + way * d, cy), (x - way * d, cy - d), (x - way * d, cy + d)],
            )
            hit = pygame.Rect(0, 0, px(38), rect.h)
            hit.center = (x, cy)
            self.zones.add(hit, ("bpm", way))
        slider = pygame.Rect(number.right + px(46), rect.top, 0, rect.h)
        slider.width = rect.right - px(10) - slider.left
        track = pygame.Rect(slider.left + px(10), 0, slider.width - px(20), px(10))
        track.centery = rect.centery
        k = (self.bpm - MIN_BPM) / (MAX_BPM - MIN_BPM)
        pygame.draw.rect(screen, ui.PANEL_EDGE, track, border_radius=px(5))
        done = pygame.Rect(track.left, track.top, round(track.width * k), track.h)
        pygame.draw.rect(screen, art.GOLD, done, border_radius=px(5))
        pygame.draw.circle(screen, art.WHITE, (done.right, track.centery), px(12))
        pygame.draw.circle(screen, art.ORANGE, (done.right, track.centery), px(8))
        self.zones.add(slider, "slider")

    def _draw_tabs(self, room: pygame.Rect) -> None:
        screen, text, px = self.screen, self.text, self.px
        words = [text.width(name.upper(), ui.CAPTION, True) for name in GROUPS]
        spare = (room.width - sum(words)) / len(GROUPS)  # shared out, so the longest fits
        for i, name in enumerate(GROUPS):
            left = room.left + round(sum(words[:i]) + spare * i)
            rect = pygame.Rect(left, room.top, round(words[i] + spare) - px(4), room.height)
            chosen = i == self.group
            art.button(screen, rect, art.ORANGE if chosen else art.BLUE, text.scale, chosen, 12)
            text.draw(
                screen, name.upper(), ui.CAPTION, rect.center, ui.TEXT, "center", display=True
            )
            count = sum(e.name in self.checked for e in EXERCISES if e.group == name)
            if count:  # how many of this group are in the set
                at = (rect.right - px(6), rect.top + px(2))
                pygame.draw.circle(screen, art.WHITE, at, px(12))
                text.draw(screen, str(count), ui.CAPTION, at, ui.INK, "center")
            self.zones.add(rect, ("group", i))

    def _draw_check(self, box: pygame.Rect, name: str) -> None:
        """A checkbox; checked, it holds the exercise's place in the order."""
        screen, px = self.screen, self.px
        on = name in self.checked
        pygame.draw.rect(screen, art.GREEN if on else art.WHITE, box, border_radius=px(5))
        pygame.draw.rect(screen, ui.INK, box, max(1, px(2)), border_radius=px(5))
        if on:
            self.text.draw(screen, str(self.checked.index(name) + 1), ui.CAPTION, box.center,
                           ui.TEXT, "center", display=True)  # fmt: skip

    def _draw_list(self, room: pygame.Rect) -> None:
        screen, text, px = self.screen, self.text, self.px
        listed = self.listed
        # As many whole rows as fit, the same size in every group; a longer group scrolls.
        shown = max(1, room.height // px(MIN_ROW_H + 6))
        step = min(px(ROW_H + GAP), room.height // shown)
        row_h = step - px(6)
        self._top = max(self.row - shown + 1, min(self._top, self.row, len(listed) - shown), 0)
        width = room.width - px(SLIDE)
        if shown < len(listed):
            width -= px(18)
            track = pygame.Rect(room.right - px(8), room.top, px(8), shown * step - px(6))
            pygame.draw.rect(screen, ui.WELL, track)
            thumb = track.copy()
            thumb.h = track.h * shown // len(listed)
            thumb.y += (track.h - thumb.h) * self._top // (len(listed) - shown)
            pygame.draw.rect(screen, art.GOLD, thumb)
        for i, ex in enumerate(listed[self._top : self._top + shown], self._top):
            chosen = i == self.row
            rect = pygame.Rect(room.left + (px(SLIDE) if chosen else 0),
                               room.top + (i - self._top) * step, width, row_h)  # fmt: skip
            x = chrome.list_row(screen, text, rect, chosen, art.GREEN)
            self.zones.add(rect, ("row", i))
            side = min(px(28), row_h - px(10))
            box = pygame.Rect(x, 0, side, side)
            box.centery = rect.centery
            self._draw_check(box, ex.name)
            length = text.draw(screen, minutes(ex.bars * 240 / self.bpm), ui.CAPTION,
                               (rect.right - px(18), rect.centery),
                               chrome.row_ink(chosen, strong=False), "midright")  # fmt: skip
            x = box.right + px(12)
            name = text.fit(ex.name.upper(), ui.CAPTION + 2, length.left - x - px(12), True)
            text.draw(screen, name, ui.CAPTION + 2, (x, rect.centery), chrome.row_ink(chosen),
                      "midleft", display=True)  # fmt: skip

    def _draw_foot(self, rect: pygame.Rect) -> None:
        """What is in the set, in order, and the buttons to clear and start it."""
        screen, text, px = self.screen, self.text, self.px
        art.plate(screen, rect, text.scale)
        names, bpm = self.choice()
        start = pygame.Rect(rect.right - px(174), rect.top + px(10), px(160), px(38))
        if not self.checked:
            start.centery = rect.centery
        chrome.button(screen, text, start, art.GREEN, "Enter", "START", lit=bool(self.checked))
        self.zones.add(start, "start")
        if self.checked:
            clear = start.move(0, start.h + px(5))
            chrome.button(screen, text, clear, art.RED, "C", "CLEAR")
            self.zones.add(clear, "clear")
            count = f"{len(names)} chosen"
            order = [f"{i + 1} {name}" for i, name in enumerate(names)]
        else:
            count, order = "None chosen", [f"Enter plays {names[0]}"]
        x, room = rect.left + px(16), start.left - px(30) - rect.left
        text.draw(screen, text.fit(f"{count}, {minutes(set_seconds(names, bpm))}", ui.BODY, room,
                                   True), ui.BODY, (x, rect.top + px(24)), ui.LABEL, "midleft",
                  display=True)  # fmt: skip
        lines = [""]
        for item in order:
            more = f"{lines[-1]}, {item}" if lines[-1] else item
            if len(lines) == 1 and lines[0] and text.width(more, ui.CAPTION) > room:
                lines.append(item)  # the second line is cut short if it runs over
            else:
                lines[-1] = more
        for i, line in enumerate(lines):
            text.draw(screen, text.fit(line, ui.CAPTION, room), ui.CAPTION,
                      (x, rect.top + px(52 + 24 * i)), ui.TEXT, "midleft")  # fmt: skip

    def _draw_lesson(self, rect: pygame.Rect, now: float) -> None:
        """The highlighted exercise: what it is and how it is played."""
        text, px, ex = self.text, self.px, self.exercise
        inner = art.panel(self.screen, rect, text.scale, accent=art.GREEN)
        inner = inner.inflate(-px(20), -px(16))
        tip = text.draw(self.screen, f"Try {ex.bpm} BPM", ui.CAPTION,
                        (inner.right, inner.top + px(26)), ui.LABEL, "midright")  # fmt: skip
        title = text.fit(ex.name.upper(), ui.TITLE + 4, tip.left - inner.left - px(16), True)
        ui.fancy(text, self.screen, title, ui.TITLE + 4, (inner.left, inner.top + px(26)),
                 ui.CHROME_FILL, "midleft")  # fmt: skip
        y = inner.top + px(54)
        font = text.font(ui.BODY)
        for line in chrome.wrap(ex.blurb, font, inner.width)[:3]:
            text.draw(self.screen, line, ui.BODY, (inner.left, y), ui.TEXT)
            y += font.get_linesize()
        y += px(8)
        self.lesson.draw(self.screen, pygame.Rect(inner.left, y, inner.width, inner.bottom - y),
                         ex, self.bpm, now)  # fmt: skip

    def draw(self, now: float) -> None:
        screen, text, px = self.screen, self.text, self.px
        self.zones.clear()
        self.backdrop.draw(screen, 0.0 if self.config.reduce_motion else now)
        hint = (
            "Left Right tempo    Shift 10 BPM    Up Down exercise    Space add    Tab group    "
            "Enter start    Esc back"
        )
        notice = (self.note, ui.LABEL) if self.note else None
        plate, content = chrome.screen_frame(screen, text, self.title, hint, notice=notice)
        self.zones.add(plate, "back")
        gap = px(GAP)
        left = pygame.Rect(content.left, content.top, min(px(LIST_W), content.width // 2),
                           content.height)  # fmt: skip
        self._draw_tempo(pygame.Rect(left.left, left.top, left.w, px(TEMPO_H)))
        tabs = pygame.Rect(left.left, left.top + px(TEMPO_H) + gap, left.w, px(TAB_H))
        self._draw_tabs(tabs)
        foot = pygame.Rect(left.left, left.bottom - px(FOOT_H), left.w, px(FOOT_H))
        top = tabs.bottom + gap
        self._draw_list(pygame.Rect(left.left, top, left.w, foot.top - gap - top))
        self._draw_foot(foot)
        x = left.right + px(20)
        self._draw_lesson(pygame.Rect(x, content.top, content.right - x, content.height), now)
