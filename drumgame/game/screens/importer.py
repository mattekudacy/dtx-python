"""Import songs from a zip: pick one found in Downloads, or drop one on the window."""

from __future__ import annotations

import time
from pathlib import Path

import pygame

from drumgame.config import Config
from drumgame.game import art, chrome, pads, theme, ui
from drumgame.game.screens.base import Screen
from drumgame.importer import ImportFailed, find_zips, import_zip

ROW_H = 56
ROW_GAP = 8
SLIDE = 18


class ImportScreen(Screen):
    pad_keys = pads.MENU_KEYS
    background_music = True

    def __init__(
        self,
        screen: pygame.Surface,
        config: Config,
        songs_dir: str | Path,
        zips: list[Path] | None = None,
    ) -> None:
        self.songs_dir = Path(songs_dir)
        self.zips = find_zips() if zips is None else list(zips)
        self.row = 0
        self.imported = 0  # songs added while this screen was open
        self.notice = ("", ui.TEXT)
        self.notice_until = 0.0
        self.quit_requested = False
        super().__init__(screen, config)

    def arrange(self) -> None:
        self.backdrop = theme.Backdrop(self.screen.get_size())

    def say(self, words: str, color: ui.Color = ui.TEXT, seconds: float = 8.0) -> None:
        self.notice = (words, color)
        self.notice_until = time.perf_counter() + seconds

    def move(self, delta: int) -> None:
        if self.zips:
            self.row = (self.row + delta) % len(self.zips)
            self.sounds.move()

    def import_path(self, path: Path) -> bool:
        """Unpack one zip and say how it went."""
        self.say(f"Importing {path.name}...", ui.TEXT_DIM)
        self.draw(time.perf_counter())
        self.present()
        try:
            result = import_zip(path, self.songs_dir)
        except ImportFailed as exc:
            self.say(str(exc), ui.WARN)
            self.sounds.deny()
            return False
        self.imported += len(result.folders)
        self.say(result.summary(), ui.OK if result.ok else ui.WARN)
        (self.sounds.select if result.ok else self.sounds.deny)()
        if path not in self.zips and path.exists():
            self.zips.insert(0, path)
            self.row = 0
        return result.ok

    def drop(self, name: str) -> None:
        path = Path(name)
        if path.suffix.lower() == ".zip":
            self.import_path(path)
        else:
            self.say("Drop a .zip file of songs.", ui.WARN)
            self.sounds.deny()

    def run(self, max_seconds: float | None = None) -> int:
        """Show the screen until the player leaves. Returns how many songs were added."""
        clock = pygame.time.Clock()
        started = time.perf_counter()
        running = True
        while running:
            wall = time.perf_counter()
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    self.quit_requested = True
                    running = False
                elif self.system_event(event):
                    pass
                elif event.type == pygame.DROPFILE:
                    self.drop(event.file)
                elif event.type == pygame.KEYDOWN:
                    if event.key in (pygame.K_ESCAPE, pygame.K_BACKSPACE):
                        running = False
                        self.sounds.back()
                    elif event.key == pygame.K_UP:
                        self.move(-1)
                    elif event.key == pygame.K_DOWN:
                        self.move(1)
                    elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER) and self.zips:
                        self.import_path(self.zips[self.row])
                elif event.type == pygame.MOUSEMOTION:
                    tag = self.hover(event)
                    if isinstance(tag, tuple) and tag[1] != self.row:
                        self.row = tag[1]
                        self.sounds.move()
                elif event.type == pygame.MOUSEWHEEL and event.y:
                    self.move(-1 if event.y > 0 else 1)
                elif event.type == pygame.MOUSEBUTTONDOWN and event.button in (1, 3):
                    tag = self.hover(event)
                    if event.button == 3 or tag == "back":
                        running = False
                        self.sounds.back()
                    elif isinstance(tag, tuple):
                        if tag[1] == self.row:
                            self.import_path(self.zips[tag[1]])
                        else:
                            self.row = tag[1]
                            self.sounds.move()
            self.draw(wall)
            self.present()
            clock.tick(60)
            if max_seconds is not None and wall - started >= max_seconds:
                running = False
        return self.imported

    def draw(self, now: float) -> None:
        screen, text, px = self.screen, self.text, self.px
        self.zones.clear()
        self.backdrop.draw(screen, 0.0 if self.config.reduce_motion else now)
        hint = "Up Down choose    Enter import    Esc back"
        notice = self.notice if self.notice[0] and time.perf_counter() < self.notice_until else None
        plate, content = chrome.screen_frame(screen, text, "IMPORT SONGS", hint, notice=notice)
        self.zones.add(plate, "back")
        if not self.zips:
            box = pygame.Rect(content.left, content.top, min(px(760), content.width), px(190))
            inner = art.panel(screen, box, text.scale, accent=art.GREEN)
            ui.fancy(
                text, screen, "DROP A ZIP HERE", ui.VALUE, (inner.left + px(28), inner.top + px(26))
            )
            words = (
                "No song zips found in Downloads. Drag a .zip onto this window "
                f"to add it to {self.songs_dir}."
            )
            y = inner.top + px(100)
            for line in chrome.wrap(words, text.font(ui.BODY), inner.width - px(56))[:3]:
                text.draw(screen, line, ui.BODY, (inner.left + px(28), y), ui.TEXT_DIM)
                y += text.font(ui.BODY).get_linesize() + px(4)
            return
        words = "Zips with songs in your Downloads folder, or drop one on this window."
        chrome.message(screen, text, words, (content.left, content.top), content.width, ui.TEXT,
                       "topleft")  # fmt: skip
        top = content.top + px(58)
        step = min(px(ROW_H + ROW_GAP), (content.bottom - top) // max(len(self.zips), 1))
        row_h = max(px(28), step - px(8))
        size = ui.BODY if row_h >= px(40) else ui.CAPTION + 2
        first = max(0, min(self.row - 3, len(self.zips) - max(1, (content.bottom - top) // step)))
        visible = max(1, (content.bottom - top) // step)
        width = min(px(900), content.width)
        for slot, i in enumerate(range(first, min(len(self.zips), first + visible))):
            path = self.zips[i]
            chosen = i == self.row
            rect = pygame.Rect(content.left + (px(SLIDE) if chosen else 0), top + slot * step,
                               width - px(SLIDE), row_h)  # fmt: skip
            x = chrome.list_row(screen, text, rect, chosen, art.GREEN)
            self.zones.add(rect, ("zip", i))
            try:
                mb = f"{path.stat().st_size / 1e6:.0f} MB"
            except OSError:
                mb = ""
            tint = chrome.row_ink(chosen, strong=False)
            sz = text.draw(screen, mb, size, (rect.right - px(22), rect.centery), tint,
                           "midright", display=True)  # fmt: skip
            name = text.fit(path.name, size, sz.left - x - px(20))
            text.draw(screen, name, size, (x, rect.centery), chrome.row_ink(chosen),
                      "midleft")  # fmt: skip
