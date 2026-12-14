"""A themed menu page: a list of items, what the chosen one does, and a status
strip. The main menu, Training and Setup are all this screen with different
pages (see pages.py)."""

from __future__ import annotations

import time
from dataclasses import dataclass

import pygame

from drumgame.config import Config
from drumgame.game import theme, ui
from drumgame.game.pages import Item, Page
from drumgame.game.screens.base import Screen

MARGIN = 70
CARD_H = 74
CARD_GAP = 14
CARD_W = 500
SKEW = 24
SLIDE = 36  # how far the chosen card slides out
MESSAGE_S = 6.0


@dataclass(frozen=True)
class Status:
    """What the strip along the bottom reports."""

    midi: str
    midi_ok: bool
    offset_ms: float
    calibrated: bool


def wrap(text: str, font: pygame.font.Font, width: int) -> list[str]:
    """Break `text` into lines no wider than `width` (a word wider than that stays whole)."""
    lines: list[str] = []
    line = ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if line and font.size(trial)[0] > width:
            lines.append(line)
            line = word
        else:
            line = trial
    if line:
        lines.append(line)
    return lines


class HubScreen(Screen):
    def __init__(self, screen: pygame.Surface, config: Config, page: Page, status_fn) -> None:
        self.page = page
        self.status_fn = status_fn
        self.selected = page.first_enabled()
        self.quit_requested = False  # the window was closed
        self._message = ""
        self._message_until = 0.0
        self._born: float | None = None  # when the page opened, for the slide-in
        self._last: float | None = None
        self._pull: dict[int, float] = {}  # how far out each card is slid, 0 to 1
        super().__init__(screen, config)

    def arrange(self) -> None:
        self.backdrop = theme.Backdrop(self.screen.get_size())

    # -- state ---------------------------------------------------------------

    @property
    def item(self) -> Item:
        return self.page.items[self.selected]

    def move(self, delta: int) -> None:
        n = len(self.page.items)
        self.selected = (self.selected + delta) % n
        self.sounds.move()

    def show_message(self, message: str, seconds: float = MESSAGE_S) -> None:
        self._message = message
        self._message_until = time.perf_counter() + seconds

    def choose(self) -> Item | None:
        """The chosen item, or None (with a message) if it is not available yet."""
        item = self.item
        if not item.enabled:
            self.show_message(f"{item.label} is not built yet.")
            self.sounds.deny()
            return None
        self.sounds.select()
        return item

    # -- running -------------------------------------------------------------

    def run(self, max_seconds: float | None = None) -> Item | None:
        """Show the page until an item is chosen (returned) or the player goes
        back (None). Closing the window also returns None, with quit_requested set."""
        frame_clock = pygame.time.Clock()
        started = time.perf_counter()
        self._born = None  # the cards slide in again each time the page is shown
        result: Item | None = None
        running = True
        while running:
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    self.quit_requested = True
                    running = False
                elif self.system_event(event):
                    pass
                elif event.type == pygame.KEYDOWN:
                    key = event.key
                    if key in (pygame.K_ESCAPE, pygame.K_BACKSPACE):
                        running = False
                        self.sounds.back()
                    elif key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
                        result = self.choose()
                        running = result is None
                    elif key == pygame.K_UP:
                        self.move(-1)
                    elif key == pygame.K_DOWN:
                        self.move(1)
            now = time.perf_counter()
            self.draw(now)
            pygame.display.flip()
            frame_clock.tick(60)
            if max_seconds is not None and now - started >= max_seconds:
                running = False
        return result

    def confirm(self, question: str, detail: str = "", max_seconds: float | None = None) -> bool:
        """Ask a yes or no question. Enter confirms; Esc or N does not."""
        frame_clock = pygame.time.Clock()
        started = time.perf_counter()
        while True:
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    self.quit_requested = True
                    return False
                if self.system_event(event):
                    continue
                if event.type == pygame.KEYDOWN:
                    if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_y):
                        self.sounds.select()
                        return True
                    if event.key in (pygame.K_ESCAPE, pygame.K_n, pygame.K_BACKSPACE):
                        self.sounds.back()
                        return False
            now = time.perf_counter()
            self.draw(now)
            self._draw_dialog(question, detail)
            pygame.display.flip()
            frame_clock.tick(60)
            if max_seconds is not None and now - started >= max_seconds:
                return False

    # -- drawing -------------------------------------------------------------

    def draw(self, now: float) -> None:
        screen, px = self.screen, self.px
        w, _h = screen.get_size()
        still = self.config.reduce_motion
        self.backdrop.draw(screen, 0.0 if still else now)
        self._draw_header(now)
        top = px(170)
        pitch = px(CARD_H + CARD_GAP)
        if self._born is None:
            self._born = now
        dt = 0.0 if self._last is None else now - self._last
        self._last = now
        for i, item in enumerate(self.page.items):
            target = 1.0 if i == self.selected else 0.0
            pull = target if still else theme.approach(self._pull.get(i, 0.0), target, dt)
            self._pull[i] = pull
            slide = 1.0 if still else theme.entrance(now, self._born, i)
            rect = pygame.Rect(px(MARGIN + 20), top + i * pitch, px(CARD_W), px(CARD_H))
            self._draw_card(
                item, i == self.selected, rect.move(-round(px(90) * (1 - slide)), 0), now, pull
            )
        panel = pygame.Rect(
            px(MARGIN + CARD_W + 110),
            top,
            w - px(2 * MARGIN + CARD_W + 110 - 20),
            max(len(self.page.items), 3) * pitch - px(CARD_GAP),
        )
        self._draw_detail(panel, now)
        self._draw_footer(now)

    def _draw_header(self, now: float) -> None:
        screen, text, px = self.screen, self.text, self.px
        x, y = px(MARGIN), px(44)
        if self.page.id != "main":  # a back arrow, as on the reference
            pygame.draw.polygon(
                screen,
                theme.CYAN,
                [(x, y + px(20)), (x + px(26), y + px(2)), (x + px(26), y + px(38))],
                0,
            )
            x += px(44)
        rect = text.draw(
            screen, self.page.title.upper(), ui.VALUE, (x, y), theme.TEXT_GLOW, display=True
        )
        pygame.draw.line(
            screen,
            theme.PINK,
            (rect.left, rect.bottom + px(6)),
            (rect.left + px(240), rect.bottom + px(6)),
            max(2, px(3)),
        )
        pygame.draw.line(
            screen,
            theme.CYAN,
            (rect.left + px(250), rect.bottom + px(6)),
            (rect.left + px(290), rect.bottom + px(6)),
            max(2, px(3)),
        )

    def _draw_card(
        self, item: Item, chosen: bool, rect: pygame.Rect, now: float, pull: float | None = None
    ) -> None:
        screen, text, px = self.screen, self.text, self.px
        rect = rect.move(round(px(SLIDE) * (float(chosen) if pull is None else pull)), 0)
        if chosen:
            theme.neon_card(
                screen, rect, theme.CYAN, px(SKEW), 0.7 + 0.3 * theme.pulse(now), max(2, px(3))
            )
        else:
            theme.neon_card(screen, rect, theme.PINK, px(SKEW), 0.0 if not item.enabled else 0.3)
        color = theme.TEXT_GLOW if chosen else (ui.TEXT_DIM if item.enabled else ui.TEXT_FAINT)
        text.draw(
            screen,
            item.label.upper(),
            ui.TITLE,
            (rect.left + px(SKEW + 28), rect.centery),
            color,
            "midleft",
            display=True,
        )
        if not item.enabled:
            text.draw(
                screen,
                "SOON",
                ui.CAPTION,
                (rect.right - px(SKEW + 18), rect.centery),
                theme.YELLOW,
                "midright",
                display=True,
            )
        elif item.page:
            x = rect.right - px(SKEW + 26)  # a chevron: this opens another page
            c = theme.CYAN if chosen else theme.CARD_EDGE
            pygame.draw.lines(
                screen,
                c,
                False,
                [
                    (x - px(8), rect.centery - px(10)),
                    (x, rect.centery),
                    (x - px(8), rect.centery + px(10)),
                ],
                max(2, px(3)),
            )

    def _draw_detail(self, rect: pygame.Rect, now: float) -> None:
        screen, text, px = self.screen, self.text, self.px
        item = self.item
        theme.neon_card(screen, rect, theme.VIOLET, px(SKEW), 0.35)
        x, y = rect.left + px(SKEW + 40), rect.top + px(34)
        inner = rect.width - px(SKEW + 90)
        text.draw(
            screen,
            text.fit(item.label.upper(), ui.VALUE, inner, True),
            ui.VALUE,
            (x, y),
            theme.TEXT_GLOW,
            display=True,
        )
        y += px(78)
        if not item.enabled:
            text.draw(screen, "COMING SOON", ui.CAPTION, (x, y), theme.YELLOW, display=True)
            y += px(36)
        font = text.font(ui.BODY)
        for line in wrap(item.hint, font, inner):
            text.draw(screen, line, ui.BODY, (x, y), ui.TEXT_DIM)
            y += font.get_linesize() + px(4)

    def _draw_footer(self, now: float) -> None:
        screen, text, px = self.screen, self.text, self.px
        w, h = screen.get_size()
        status: Status = self.status_fn()
        y = h - px(MARGIN) // 2 - px(40)
        dot = theme.CYAN if status.midi_ok else theme.YELLOW
        pygame.draw.circle(screen, dot, (px(MARGIN) + px(6), y + px(12)), px(6))
        label = text.draw(
            screen,
            text.fit(status.midi, ui.CAPTION + 2, w // 2 - px(MARGIN)),
            ui.CAPTION + 2,
            (px(MARGIN + 22), y),
            ui.TEXT,
        )
        if status.calibrated:
            note, color = f"Timing offset {status.offset_ms:+.0f} ms", ui.TEXT_DIM
        else:
            note, color = "Not calibrated: Setup > Calibrate latency", theme.YELLOW
        text.draw(
            screen,
            text.fit(note, ui.CAPTION + 2, w - label.right - px(2 * MARGIN)),
            ui.CAPTION + 2,
            (w - px(MARGIN), y),
            color,
            "topright",
        )
        hints = (
            "Up Down choose    Enter open    Esc back"
            if self.page.id != "main"
            else "Up Down choose    Enter open    Esc quit"
        )
        text.draw(
            screen, hints, ui.CAPTION, (px(MARGIN), h - px(MARGIN) // 2), ui.TEXT_DIM, "midleft"
        )
        if self._message and time.perf_counter() < self._message_until:
            text.draw(
                screen,
                text.fit(self._message, ui.BODY, w - px(2 * MARGIN)),
                ui.BODY,
                (px(MARGIN), y - px(44)),
                theme.YELLOW,
            )

    def _draw_dialog(self, question: str, detail: str) -> None:
        screen, text, px = self.screen, self.text, self.px
        w, h = screen.get_size()
        shade = pygame.Surface((w, h), pygame.SRCALPHA)
        shade.fill((6, 2, 16, 190))
        screen.blit(shade, (0, 0))
        card = pygame.Rect(0, 0, min(px(760), w - px(80)), px(260))
        card.center = (w // 2, h // 2)
        theme.neon_card(screen, card, theme.PINK, px(SKEW), 1.0, max(2, px(3)))
        inner = card.width - px(2 * SKEW + 80)
        x = card.left + px(SKEW + 40)
        text.draw(
            screen,
            text.fit(question.upper(), ui.TITLE, inner, True),
            ui.TITLE,
            (x, card.top + px(36)),
            theme.TEXT_GLOW,
            display=True,
        )
        y = card.top + px(100)
        font = text.font(ui.BODY)
        for line in wrap(detail, font, inner):
            text.draw(screen, line, ui.BODY, (x, y), ui.TEXT_DIM)
            y += font.get_linesize() + px(4)
        text.draw(
            screen,
            "Enter yes    Esc no",
            ui.CAPTION,
            (x, card.bottom - px(48)),
            theme.CYAN,
            display=True,
        )
