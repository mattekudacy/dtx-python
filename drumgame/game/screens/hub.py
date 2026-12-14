"""A themed menu page: a column of glossy buttons, what the chosen one does,
and a status bar. The main menu, Training and Setup are all this screen with
different pages (see pages.py)."""

from __future__ import annotations

import time
from dataclasses import dataclass

import pygame

from drumgame import brand
from drumgame.config import Config
from drumgame.game import art, chrome, theme, ui
from drumgame.game.chrome import wrap
from drumgame.game.pages import Item, Page
from drumgame.game.screens.base import Screen

__all__ = ["HubScreen", "Status", "wrap"]

MARGIN = 60
# main menu: big buttons down the right
MAIN_W = 560
MAIN_H = 112
MAIN_GAP = 18
# Training and Setup: a column of buttons and a detail panel
CARD_H = 74
CARD_GAP = 14
CARD_W = 520
SLIDE = 36  # how far the chosen button slides out
MESSAGE_S = 6.0
STATUS_H = 60
VERSION = "drumgame"


@dataclass(frozen=True)
class Status:
    """What the bar along the bottom reports."""

    midi: str
    midi_ok: bool
    offset_ms: float
    calibrated: bool


class HubScreen(Screen):
    background_music = True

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

    def _hover(self, event: pygame.event.Event) -> None:
        """Moving the mouse over a button chooses it."""
        tag = self.hover(event)
        if isinstance(tag, tuple) and tag[0] == "item" and tag[1] != self.selected:
            self.selected = tag[1]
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
                elif event.type == pygame.MOUSEMOTION:
                    self._hover(event)
                elif event.type == pygame.MOUSEWHEEL and event.y:
                    self.move(-1 if event.y > 0 else 1)
                elif event.type == pygame.MOUSEBUTTONDOWN and event.button in (1, 3):
                    tag = self.hover(event)
                    if event.button == 3 or tag == "back":
                        running = False
                        self.sounds.back()
                    elif isinstance(tag, tuple) and tag[0] == "item":
                        self.selected = tag[1]
                        result = self.choose()
                        running = result is None
            now = time.perf_counter()
            self.draw(now)
            self.present()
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
                elif event.type == pygame.MOUSEBUTTONDOWN and event.button in (1, 3):
                    tag = self.hover(event)
                    if event.button == 1 and tag == "yes":
                        self.sounds.select()
                        return True
                    if event.button == 3 or tag == "no":
                        self.sounds.back()
                        return False
            now = time.perf_counter()
            self.draw(now)
            self._draw_dialog(question, detail)
            self.present()
            frame_clock.tick(60)
            if max_seconds is not None and now - started >= max_seconds:
                return False

    # -- drawing -------------------------------------------------------------

    def draw(self, now: float) -> None:
        still = self.config.reduce_motion
        self.zones.clear()
        self.backdrop.draw(self.screen, 0.0 if still else now)
        if self._born is None:
            self._born = now
        dt = 0.0 if self._last is None else now - self._last
        self._last = now
        for i in range(len(self.page.items)):
            target = 1.0 if i == self.selected else 0.0
            pull = target if still else theme.approach(self._pull.get(i, 0.0), target, dt)
            self._pull[i] = pull
        if self.page.id == "main":
            self._draw_main(now, still)
        else:
            self._draw_page(now, still)
        self._draw_footer(now)

    def _slide(self, now: float, i: int, still: bool) -> float:
        return 1.0 if still else theme.entrance(now, self._born or now, i)

    # the main menu: logo on the left, big buttons on the right

    def _draw_main(self, now: float, still: bool) -> None:
        screen, px = self.screen, self.px
        w, h = screen.get_size()
        logo_bottom = self._draw_logo(px(MARGIN), px(44))
        # the mascot, between the logo and the status bar, left of the buttons
        mh = h - px(STATUS_H) - logo_bottom - px(10)
        mw = w // 2 - px(MARGIN) - px(10)
        if mh > px(120):
            mascot = art.mascot_surface(mw, mh)
            if mascot is not None:
                screen.blit(
                    mascot, mascot.get_rect(bottomleft=(px(MARGIN) - px(10), h - px(STATUS_H)))
                )
            else:  # no picture available: the silhouette
                fallback = art.asset_surface(
                    "drummer", min(mh * 5 // 4, mw), min(mh * 5 // 4, mw) * 4 // 5
                )
                screen.blit(
                    fallback, fallback.get_rect(midbottom=(px(MARGIN) + px(250), h - px(STATUS_H)))
                )
        bw = min(px(MAIN_W), w // 2 - px(20))
        n = len(self.page.items)
        room = h - px(STATUS_H) - px(40) - px(36)
        bh = min(px(MAIN_H), (room - (n - 1) * px(MAIN_GAP)) // n)
        top = px(36) + (room - (n * bh + (n - 1) * px(MAIN_GAP))) // 2
        for i, item in enumerate(self.page.items):
            slide = self._slide(now, i, still)
            x = (
                w
                - px(MARGIN)
                - bw
                - round(px(SLIDE) * self._pull[i])
                + round(px(140) * (1 - slide))
            )
            rect = pygame.Rect(x, top + i * (bh + px(MAIN_GAP)), bw, bh)
            self._draw_big_button(item, rect, i == self.selected)
            self.zones.add(rect, ("item", i))

    def _draw_logo(self, x: int, y: int) -> int:
        """The game's name in chrome over its emblem. Returns the bottom edge."""
        screen, text, px = self.screen, self.text, self.px
        size = ui.GRADE - 50
        emblem = px(190)
        surf = art.asset_surface("emblem", emblem, emblem)
        screen.blit(surf, (x + px(250), y - px(20)))
        r = ui.fancy(
            text,
            screen,
            brand.TITLE,
            size,
            (x, y + px(40)),
            ui.CHROME_FILL,
            outline=(12, 22, 66),
            glow=(80, 140, 255),
        )
        line_y = r.bottom + px(14)
        lx = r.left + px(10)
        tag = pygame.Rect(lx, line_y - px(2), px(300), px(34))
        art.plate(screen, tag, text.scale, cut=8)
        text.draw(
            screen,
            brand.TAGLINE.upper(),
            ui.CAPTION,
            tag.center,
            ui.TEXT,
            "center",
            display=True,
        )
        return tag.bottom

    def _draw_big_button(self, item: Item, rect: pygame.Rect, chosen: bool) -> None:
        screen, text, px = self.screen, self.text, self.px
        color = art.BUTTON_COLORS.get(item.color, art.STEEL) if item.enabled else art.STEEL
        art.button(screen, rect, color, text.scale, lit=chosen, skew=22, cut=16)
        light = art.shade(color, 0.55 if chosen else 0.35)
        x = rect.left + px(48)
        title_size = ui.VALUE + 8 if rect.h >= px(100) else ui.VALUE
        ui.fancy(
            text,
            screen,
            item.label.upper(),
            title_size,
            (x, rect.top + rect.h * 0.36),
            ui.fill_from(light),
            "midleft",
            outline=art.shade(color, -0.75),
        )
        sub = item.tagline.upper() if item.tagline else ""
        if not item.enabled:
            sub = "COMING SOON"
        if sub:
            strip = pygame.Rect(x - px(14), rect.top + rect.h * 0.62, rect.w - px(150), px(30))
            art.plate(screen, strip, text.scale, alpha=0.6, cut=6)
            text.draw(
                screen,
                text.fit(sub, ui.CAPTION, strip.w - px(20)),
                ui.CAPTION,
                (strip.left + px(12), strip.centery),
                ui.TEXT,
                "midleft",
                display=True,
            )
        if item.icon:
            side = min(px(72), rect.h - px(30))
            icon = art.icon_surface(item.icon, side, side, art.shade(color, 0.2))
            screen.blit(icon, icon.get_rect(midright=(rect.right - px(40), rect.centery)))

    # Training and Setup: buttons on the left, the chosen one explained on the right

    def _draw_page(self, now: float, still: bool) -> None:
        screen, px = self.screen, self.px
        w, h = screen.get_size()
        plate = chrome.title_plate(screen, self.text, self.page.title.upper())
        self.zones.add(plate, "back")
        top = plate.bottom + px(34)
        n = len(self.page.items)
        room = h - px(STATUS_H) - px(30) - top
        pitch = min(px(CARD_H + CARD_GAP), room // max(n, 1))
        card_h = pitch - px(CARD_GAP)
        card_w = min(px(CARD_W), w // 2 - px(MARGIN))
        for i, item in enumerate(self.page.items):
            slide = self._slide(now, i, still)
            x = px(MARGIN) + round(px(SLIDE) * self._pull[i]) - round(px(90) * (1 - slide))
            card = pygame.Rect(x, top + i * pitch, card_w, card_h)
            self._draw_card(item, i == self.selected, card)
            self.zones.add(card, ("item", i))
        left = px(MARGIN) + card_w + px(SLIDE) + px(50)
        panel = pygame.Rect(left, top - px(8), w - left - px(MARGIN), max(n, 3) * pitch)
        self._draw_detail(panel)

    def _draw_card(self, item: Item, chosen: bool, rect: pygame.Rect) -> None:
        screen, text, px = self.screen, self.text, self.px
        color = art.BUTTON_COLORS.get(item.color, art.STEEL) if item.enabled else art.STEEL
        art.button(screen, rect, color, text.scale, lit=chosen, skew=16, cut=12)
        light = art.shade(color, 0.6 if chosen else 0.4)
        size = ui.TITLE if rect.h >= px(60) else ui.BODY
        room = rect.w - px(110)
        ui.fancy(
            text,
            screen,
            text.fit(item.label.upper(), size, room, True),
            size,
            (rect.left + px(40), rect.centery),
            ui.fill_from(light),
            "midleft",
            outline=art.shade(color, -0.75),
        )
        if not item.enabled:
            text.draw(
                screen,
                "SOON",
                ui.CAPTION,
                (rect.right - px(36), rect.centery),
                ui.WARN,
                "midright",
                display=True,
            )
        elif item.page:  # a chevron: this opens another page
            x, cy = rect.right - px(40), rect.centery
            pygame.draw.lines(
                screen,
                ui.TEXT,
                False,
                [(x - px(9), cy - px(11)), (x, cy), (x - px(9), cy + px(11))],
                max(2, px(4)),
            )

    def _draw_detail(self, rect: pygame.Rect) -> None:
        screen, text, px = self.screen, self.text, self.px
        item = self.item
        color = art.BUTTON_COLORS.get(item.color, art.STEEL)
        inner = art.panel(screen, rect, text.scale, accent=color)
        x, y = inner.left + px(28), inner.top + px(30)
        room = inner.width - px(56)
        ui.fancy(text, screen, text.fit(item.label.upper(), ui.VALUE, room, True), ui.VALUE, (x, y))
        y += px(76)
        if not item.enabled:
            text.draw(screen, "COMING SOON", ui.CAPTION, (x, y), ui.WARN, display=True)
            y += px(36)
        font = text.font(ui.BODY)
        for line in wrap(item.hint, font, room):
            if y + font.get_linesize() > inner.bottom - px(10):
                break
            text.draw(screen, line, ui.BODY, (x, y), ui.TEXT_DIM)
            y += font.get_linesize() + px(4)

    def _draw_footer(self, now: float) -> None:
        screen, text, px = self.screen, self.text, self.px
        w, _h = screen.get_size()
        status: Status = self.status_fn()
        inner = chrome.status_bar(screen, text, STATUS_H)
        cy = inner.centery
        x = inner.left + px(24)
        chrome.led(screen, text, (x, cy), status.midi_ok)
        label = text.draw(
            screen,
            text.fit(status.midi, ui.CAPTION + 2, w // 4),
            ui.CAPTION + 2,
            (x + px(18), cy),
            ui.TEXT,
            "midleft",
        )
        x = label.right + px(28)
        if status.calibrated:
            note = text.draw(
                screen,
                f"TIMING OFFSET {status.offset_ms:+.0f} ms",
                ui.CAPTION + 2,
                (x, cy),
                ui.TEXT_DIM,
                "midleft",
                display=True,
            )
        else:
            note = text.draw(
                screen,
                "NOT CALIBRATED: SETUP > CALIBRATE LATENCY",
                ui.CAPTION,
                (x, cy),
                ui.WARN,
                "midleft",
                display=True,
            )
        hints = (
            "Up Down choose    Enter open    Esc back"
            if self.page.id != "main"
            else "Up Down choose    Enter open    Esc quit"
        )
        right = inner.right - px(20)
        chrome.key_hints(screen, text, hints, (right, cy), right - note.right - px(30), "right")
        if self._message and time.perf_counter() < self._message_until:
            msg = text.fit(self._message, ui.BODY, w - px(2 * MARGIN) - px(40))
            mw = text.font(ui.BODY).size(msg)[0]
            box = pygame.Rect(px(MARGIN), inner.top - px(70), mw + px(48), px(46))
            art.plate(screen, box, text.scale, edge=ui.WARN, lit=0.6)
            text.draw(screen, msg, ui.BODY, (box.left + px(24), box.centery), ui.WARN, "midleft")

    def _draw_dialog(self, question: str, detail: str) -> None:
        self.zones.clear()
        chrome.dialog(self.screen, self.text, question, detail, self.zones)
