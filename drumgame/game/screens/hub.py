"""A themed menu page: a column of big white cards, what the chosen one does,
and a status bar. The main menu, Training and Setup are all this screen with
different pages (see pages.py)."""

from __future__ import annotations

import math
import time
import webbrowser
from collections.abc import Callable
from dataclasses import dataclass

import pygame

from drumgame import brand, updates
from drumgame.config import Config
from drumgame.game import art, chrome, pads, theme, ui
from drumgame.game.chrome import wrap
from drumgame.game.pages import Item, Page
from drumgame.game.screens.base import Screen

__all__ = ["HubScreen", "Status", "wrap"]

MARGIN = 60
# main menu: big buttons down the right
MAIN_W = 540
MAIN_H = 116
MAIN_GAP = 22
# Training and Setup: a column of buttons and a detail panel
CARD_H = 72
CARD_GAP = 18
CARD_W = 520
SLIDE = 36  # how far the chosen button slides out
MESSAGE_S = 6.0
STATUS_H = 60


@dataclass(frozen=True)
class Status:
    """What the bar along the bottom reports."""

    midi: str
    midi_ok: bool
    offset_ms: float
    calibrated: bool


def logo_size(text: ui.Text, room: int, largest: int) -> int:
    """The biggest type, up to `largest`, that sets the name in `room` pixels."""
    big = largest
    while big > ui.VALUE and text.width(brand.TITLE, big, True) > room:
        big -= 6
    return big


def make_logo(text: ui.Text, big: int, words: tuple[int, ...] = (0, 1)) -> pygame.Surface:
    """The game's name in type of size `big`, set in two steps and tilted. With
    only one of the `words` the other's place is left empty, so the picture is
    the same size and the two can be moved separately and still meet."""

    def px(n: float) -> int:  # the distances were chosen for type of size 170
        return text.px(n * max(1.0, big / 170))

    first, second = brand.TITLE[:4], brand.TITLE[4:]  # Drum / Freaks
    w1, w2 = text.width(first, big, True), text.width(second, big, True)
    canvas = pygame.Surface((w1 + w2 + px(110), px(230)), pygame.SRCALPHA)
    both = ((first, (px(30), px(118)), ui.CHROME_FILL),
            (second, (px(40) + w1, px(130)), ui.GOLD_FILL))  # fmt: skip
    spots = [both[i] for i in words]
    # Outside in: an orange keyline, then the letters with their own dark rim.
    for word, pos, _fill in spots:
        flat = ((0.0, art.ORANGE), (1.0, art.ORANGE))
        for a in range(12):
            off = (pos[0] + round(px(7) * math.cos(a * math.pi / 6)),
                   pos[1] + round(px(7) * math.sin(a * math.pi / 6)))  # fmt: skip
            ui.fancy(text, canvas, word, big, off, flat, "midleft", outline=art.ORANGE)
    for word, pos, fill in spots:
        ui.fancy(text, canvas, word, big, pos, fill, "midleft")
    return pygame.transform.rotozoom(canvas, 4, 1.0)


class HubScreen(Screen):
    pad_keys = pads.MENU_KEYS
    background_music = True

    def __init__(self, screen: pygame.Surface, config: Config, page: Page, status_fn) -> None:
        self.page = page
        self.status_fn = status_fn
        self.selected = page.first_enabled()
        self.quit_requested = False  # the window was closed
        self.new_version: Callable[[], str] = lambda: ""  # a newer release, once known
        self._message = ""
        self._message_until = 0.0
        self._born: float | None = None  # when the page opened, for the slide-in
        self._last: float | None = None
        self._pull: dict[int, float] = {}  # how far out each card is slid, 0 to 1
        super().__init__(screen, config)

    def arrange(self) -> None:
        # the lights come from behind the mascot on the main menu
        stage = (0.26, 0.5) if self.page.id == "main" else theme.STAGE
        self.backdrop = theme.Backdrop(self.screen.get_size(), stage=stage)
        self._logo: tuple[int, pygame.Surface] | None = None  # made when first drawn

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

    @property
    def _offering(self) -> str:
        """The newer version the main menu is telling the player about, or ""."""
        return self.new_version() if self.page.id == "main" else ""

    def open_download(self) -> None:
        webbrowser.open(updates.DOWNLOAD_PAGE)
        self.show_message(f"Opening {updates.DOWNLOAD_PAGE}")
        self.sounds.select()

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
                    elif key == pygame.K_u and self._offering:
                        self.open_download()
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
                    if tag == "update":
                        self.open_download()
                    elif event.button == 3 or tag == "back":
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
        pads.PADS.hold(started)  # the question is new, though the screen is not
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
        # the mascot on stage, standing behind the status bar, the logo across them
        mascot = art.mascot_surface(*self.mascot_box())
        if mascot is not None:
            screen.blit(mascot, mascot.get_rect(midbottom=self.mascot_foot(now, still)))
        screen.blit(self.logo(), self.logo_rect())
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

    # where the mascot and the logo are: the title screen flies its own to these places

    def mascot_box(self) -> tuple[int, int]:
        """The room the mascot is fitted into."""
        w, h = self.screen.get_size()
        return w // 2 - self.px(10), h - self.px(STATUS_H) - self.px(24)

    def mascot_foot(self, now: float, still: bool) -> tuple[int, int]:
        """The middle of the mascot's bottom edge, bobbing."""
        w, h = self.screen.get_size()
        hop = 0 if still else round(self.px(5) * math.sin(now * 2.2))
        return w // 4 + self.px(14), h - self.px(STATUS_H) + self.px(8) + hop

    def logo(self) -> pygame.Surface:
        """The game's name, set in two steps and tilted."""
        size = min(self.px(1000), self.screen.get_width())
        if self._logo is None or self._logo[0] != size:
            room = self.screen.get_width() // 2 - self.px(120)
            tilted = make_logo(self.text, logo_size(self.text, room, 170))
            self._logo = (size, tilted.subsurface(tilted.get_bounding_rect()).copy())
        return self._logo[1]

    def logo_rect(self) -> pygame.Rect:
        foot = self.screen.get_height() - self.px(STATUS_H) - self.px(18)
        return self.logo().get_rect(bottomleft=(self.px(24), foot))

    def _draw_big_button(self, item: Item, rect: pygame.Rect, chosen: bool) -> None:
        """A white card with a block of colour for the icon; the chosen one is
        filled with its colour."""
        screen, text, px = self.screen, self.text, self.px
        color = art.BUTTON_COLORS.get(item.color, art.STEEL) if item.enabled else art.STEEL
        art.button(screen, rect, color if chosen else (255, 255, 255), text.scale, chosen, 26)
        block = pygame.Rect(rect.left, rect.top, px(140), rect.h)
        if not chosen:
            art.button(screen, block, color, text.scale, skew=26)
        if item.icon:
            side = min(px(84), rect.h - px(24))
            icon = art.icon_surface(item.icon, side, side, art.WHITE)
            screen.blit(icon, icon.get_rect(center=block.center))
        x = block.right + px(16)
        ink = art.ink_on(color) if chosen else ui.INK
        size = 76 if rect.h >= px(100) else 58
        text.draw(screen, item.label.upper(), size, (x, rect.top + rect.h * 0.38), ink, "midleft",
                  display=True)  # fmt: skip
        sub = item.tagline if item.enabled else "Coming soon"
        if sub:
            text.draw(screen, text.fit(sub, ui.BODY, rect.right - x - px(30)), ui.BODY,
                      (x, rect.top + rect.h * 0.78), ink if chosen else ui.INK_DIM,
                      "midleft")  # fmt: skip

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
        card_h = pitch - min(px(CARD_GAP), pitch // 5)  # a long page closes up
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
        art.button(screen, rect, color if chosen else (255, 255, 255), text.scale, chosen, 16)
        if not chosen:
            art.button(screen, pygame.Rect(rect.left, rect.top, px(40), rect.h), color, text.scale,
                       skew=16)  # fmt: skip
        ink = art.ink_on(color) if chosen else ui.INK
        size = ui.VALUE if rect.h >= px(60) else ui.BODY + 2
        room = rect.w - px(110)
        text.draw(screen, text.fit(item.label.upper(), size, room, True), size,
                  (rect.left + px(56), rect.centery), ink, "midleft", display=True)  # fmt: skip
        if not item.enabled:
            text.draw(
                screen,
                "SOON",
                ui.CAPTION,
                (rect.right - px(36), rect.centery),
                ink,
                "midright",
                display=True,
            )
        elif item.page:  # a chevron: this opens another page
            x, cy = rect.right - px(40), rect.centery
            pygame.draw.lines(
                screen,
                ink,
                False,
                [(x - px(9), cy - px(11)), (x, cy), (x - px(9), cy + px(11))],
                max(2, px(4)),
            )

    def _draw_detail(self, rect: pygame.Rect) -> None:
        item = self.item
        words = item.hint if item.enabled else f"Coming soon. {item.hint}"
        color = art.BUTTON_COLORS.get(item.color, art.STEEL)
        chrome.help_panel(self.screen, self.text, rect, item.label.upper(), words, color)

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
            chrome.message(screen, text, self._message, (px(MARGIN), inner.top - px(46)),
                           w - px(2 * MARGIN))  # fmt: skip
        elif self._offering:
            words = f"U  Version {self._offering} is out: get it"
            box = chrome.message(  # top left, clear of the logo
                screen, text, words, (px(16), px(16)), w // 2, anchor="topleft"
            )
            self.zones.add(box, "update")

    def _draw_dialog(self, question: str, detail: str) -> None:
        self.zones.clear()
        chrome.dialog(self.screen, self.text, question, detail, self.zones)
