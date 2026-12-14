"""Learn mode: hit each pad so the game records which MIDI notes it sends."""

from __future__ import annotations

import queue

import pygame

from drumgame.config import Config
from drumgame.game import art, chrome, theme, ui
from drumgame.game.screens.base import Screen
from drumgame.input.mapping import LearnSession

LIST_W = 420

MESSAGES = {
    "added": "Note {note} recorded.",
    "repeat": "Note {note} again. Already recorded for this pad.",
    "soft": "Note {note} was too soft and was ignored. Hit a little harder.",
}


class LearnScreen(Screen):
    """`notes` receives (note, velocity) for every note-on the kit sends."""

    def __init__(
        self,
        screen: pygame.Surface,
        config: Config,
        notes: queue.Queue[tuple[int, int]],
        device: str,
        session: LearnSession | None = None,
    ) -> None:
        self.notes = notes
        self.device = device
        self.session = session or LearnSession()
        self.message = ""
        self.message_color: ui.Color = ui.TEXT_DIM
        super().__init__(screen, config)

    def _names(self) -> dict[str, str]:
        return {step.lane: step.name for step in self.session.steps}

    def feed(self, note: int, velocity: int) -> None:
        status = self.session.feed(note, velocity)
        if status.startswith("moved:"):
            taken_from = self._names()[status.split(":", 1)[1]]
            self.message = f"Note {note} recorded. It was listed under {taken_from} before."
            self.message_color = ui.WARN
        elif status in MESSAGES:
            self.message = MESSAGES[status].format(note=note)
            self.message_color = ui.WARN if status == "soft" else ui.TEXT_DIM

    def run(self, max_seconds: float | None = None) -> dict[int, str] | None:
        """Returns the learned note map, or None if the player cancelled."""
        frame_clock = pygame.time.Clock()
        elapsed = 0.0
        while True:
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    return None
                if self.system_event(event):
                    continue
                if event.type == pygame.MOUSEBUTTONDOWN and (
                    event.button == 3 or (event.button == 1 and self.hover(event) == "back")
                ):
                    return None
                if event.type != pygame.KEYDOWN:
                    continue
                if event.key == pygame.K_ESCAPE:
                    return None
                if event.key == pygame.K_RETURN:
                    if self.session.done:
                        return self.session.result()
                    self.session.next()
                    self.message = ""
                elif event.key == pygame.K_BACKSPACE:
                    self.session.back()
                    self.message = ""
                elif event.key == pygame.K_DELETE:
                    self.session.clear()
                    self.message = ""
            while True:
                try:
                    note, velocity = self.notes.get_nowait()
                except queue.Empty:
                    break
                self.feed(note, velocity)
            self.draw()
            self.present()
            elapsed += frame_clock.tick(60) / 1000
            if max_seconds is not None and elapsed >= max_seconds:
                return None

    # -- drawing -------------------------------------------------------------

    def arrange(self) -> None:
        self.backdrop = theme.Backdrop(self.screen.get_size(), dim=0.3)

    def draw(self) -> None:
        screen, text, px = self.screen, self.text, self.px
        self.zones.clear()
        self.backdrop.draw(screen, 0.0)
        step = self.session.current
        if step is None:
            hints = "Enter save    Backspace go back    Esc discard"
        else:
            hints = (
                "Enter next pad    Backspace previous pad    Delete clear this pad    Esc cancel"
            )
        plate, content = chrome.screen_frame(screen, text, "LEARN MY PADS", hints,
                                             (self.device, True))  # fmt: skip
        self.zones.add(plate, "back")
        list_w = min(px(LIST_W), content.width * 2 // 5)
        main = pygame.Rect(
            content.left, content.top, content.width - list_w - px(20), content.height
        )
        self._draw_list(pygame.Rect(main.right + px(20), content.top, list_w, content.height))
        color = ui.LANE_COLORS[step.lane] if step is not None else art.GOLD
        inner = art.panel(screen, main, text.scale, accent=color)
        x, width = inner.left + px(28), inner.width - px(56)
        if step is None:
            self._draw_summary(x, inner.top + px(20), width)
            return
        position = f"PAD {self.session.index + 1} OF {len(self.session.steps)}"
        chrome.label(screen, text, position, (x, inner.top + px(18)))
        y = inner.top + px(48)
        name = text.fit(step.name.upper(), ui.SCORE, width, True)
        ui.fancy(
            text,
            screen,
            name,
            ui.SCORE,
            (x, y),
            ui.fill_from(color),
            outline=art.shade(color, -0.8),
        )
        y += px(104)
        y = self.draw_lines(
            [(step.hint, ui.BODY, ui.TEXT),
             ("Hit every zone at least once, firmly.", ui.BODY, ui.TEXT_DIM)],
            x, y, width,
        )  # fmt: skip
        y += px(20)
        heard = self.session.notes[step.lane]
        if heard:
            text.draw(screen, "Notes recorded for this pad", ui.CAPTION, (x, y), ui.TEXT_DIM)
            cx = x
            for note in heard:
                tile = pygame.Rect(cx, y + px(28), text.width(str(note), ui.VALUE) + px(28), px(58))
                if tile.right > inner.right - px(20):
                    break
                art.plate(screen, tile, text.scale, edge=color, lit=0.5)
                text.draw(screen, str(note), ui.VALUE, tile.center, ui.TEXT, "center")
                cx = tile.right + px(12)
        else:
            text.draw(screen, "Waiting for a hit", ui.VALUE, (x, y + px(14)), ui.TEXT_FAINT,
                      display=True)  # fmt: skip
        if self.message and y + px(130) < inner.bottom:
            text.draw(screen, text.fit(self.message, ui.CAPTION + 2, width), ui.CAPTION + 2,
                      (x, y + px(100)), self.message_color)  # fmt: skip

    def _draw_list(self, area: pygame.Rect) -> None:
        """Every pad with what has been recorded for it; the current one marked."""
        screen, text, px = self.screen, self.text, self.px
        steps = self.session.steps
        step_h = min(px(46), area.height // max(1, len(steps)))
        for i, step in enumerate(steps):
            current = i == self.session.index
            notes = self.session.notes[step.lane]
            visited = i < self.session.index
            rect = pygame.Rect(area.left, area.top + i * step_h, area.width, step_h - px(6))
            x = chrome.list_row(screen, text, rect, current, ui.LANE_COLORS[step.lane])
            name_color = ui.LANE_COLORS[step.lane] if (current or visited) else ui.TEXT_DIM
            if notes:
                value, color = "  ".join(str(n) for n in notes), ui.TEXT
            elif visited:
                value, color = "not mapped", ui.WARN
            else:
                value, color = "", ui.TEXT_DIM
            shown = text.draw(screen, value, ui.CAPTION + 2, (rect.right - px(18), rect.centery),
                              color, "midright")  # fmt: skip
            room = (shown.left if value else rect.right) - x - px(12)
            text.draw(screen, text.fit(step.name, ui.CAPTION + 2, room), ui.CAPTION + 2,
                      (x, rect.centery), name_color, "midleft")  # fmt: skip

    def _draw_summary(self, x: int, y: int, width: int) -> None:
        screen, text, px = self.screen, self.text, self.px
        result = self.session.result()
        missing = [s.name for s in self.session.steps if not self.session.notes[s.lane]]
        heading = "ALL PADS DONE" if result else "NO NOTES RECORDED"
        ui.fancy(text, screen, text.fit(heading, ui.VALUE + 12, width, True), ui.VALUE + 12, (x, y))
        y += px(90)
        lines: list[tuple[str, int, ui.Color]] = []
        if result:
            pads = len(self.session.steps) - len(missing)
            lines.append((f"{len(result)} notes recorded across {pads} pads.", ui.BODY, ui.TEXT))
        else:
            lines.append(("Nothing to save. Go back and hit the pads.", ui.BODY, ui.TEXT))
        if missing and result:
            lines.append(("No notes for " + ", ".join(missing) + ".", ui.BODY, ui.WARN))
            lines.append(("Those lanes will not respond to the kit.", ui.BODY, ui.TEXT_DIM))
        lines.append(("Saving replaces the note map the game uses.", ui.BODY, ui.TEXT_DIM))
        self.draw_lines(lines, x, y, width)
