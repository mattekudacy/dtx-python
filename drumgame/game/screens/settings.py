"""The settings screen: audio offset, scroll speed, layout, reduced motion and
the keyboard keys. Changes are written to saved.json when the screen closes."""

from __future__ import annotations

import time

import pygame

from drumgame import features
from drumgame.config import Config
from drumgame.game import art, chrome, pads, theme, ui, video
from drumgame.game.screens.base import Screen
from drumgame.game.screens.hub import wrap
from drumgame.lanes import LANES
from drumgame.settings import Settings

ROW_H = 46
ROW_GAP = 6
ROW_W = 720
SLIDE = 18  # how far the chosen row moves in
ROWS = (
    "offset", "visual", "scroll", "layout", "motion", "fail", "video", "bright", "diag",
    "music", "click", "hits", "hitmode", "kit", "menu", "updates", "keys",
)  # fmt: skip
VOLUME_ROWS = {
    "music": "music_volume",
    "click": "click_volume",
    "hits": "hit_volume",
    "menu": "menu_volume",
}
LABELS = {
    "offset": "Audio offset",
    "visual": "Visual offset",
    "fail": "Stage failure",
    "scroll": "Scroll speed",
    "layout": "Lane layout",
    "motion": "Reduce motion",
    "updates": "Check for updates",
    "diag": "Diagnostics overlay",
    "video": "Song video",
    "bright": "Video brightness",
    "music": "Music volume",
    "click": "Click volume",
    "hits": "Hit sound volume",
    "hitmode": "Hit sounds",
    "kit": "Drum sounds",
    "menu": "Menu sound volume",
    "keys": "Keyboard keys",
}
HELP = {
    "offset": "For sound delay. Positive counts your hits as later, and draws the notes "
    "earlier to match. Calibrate measures it. Hold Shift for steps of 10.",
    "visual": "For a screen that lags behind the sound. Positive draws the notes earlier; "
    "judging is not affected. Calibrate can measure it. Hold Shift for steps of 10.",
    "fail": "On: a song ends when the gauge along the foot of the lanes empties, and "
    "sets no record. Never in practice modes, replays or warm-ups.",
    "scroll": "Seconds a note takes to fall to the hit line. Lower is faster. "
    "Hold Shift for bigger steps.",
    "layout": "Full shows all ten lanes. Compact folds them into six.",
    "updates": "On: once a day the game asks GitHub for the number of the latest version "
    "and says so on the main menu. Nothing about you is sent.",
    "motion": "On: no hit beams, and judgement text and pad targets stay still.",
    "video": "A song's video while you play. Background: behind the lanes. Window: small, "
    "beside them. Off: the usual stage.",
    "bright": "How bright the video is behind the lanes, 20 to 100. Lower keeps the notes "
    "easier to read.",
    "diag": "Show the timing overlay (frame times, input delay, clock error) from the start "
    "of every song. F3 toggles it while playing either way.",
    "music": "How loud the backing song is, 0 to 100. Hold Shift for steps of 20.",
    "click": "How loud the metronome click and count-in are, 0 to 100.",
    "hits": "How loud the drum sounds are when you hit a key, 0 to 100.",
    "hitmode": "Keyboard: only keys make a sound, since an e-kit already makes its own. "
    "Always: pads too. Off: silence.",
    "kit": "Song: the drum samples that came with the chart, where it has them. Built-in: the "
    "same simple kit for every song. Pads only sound when Hit sounds is Always.",
    "menu": "How loud the small sounds are when you move around the menus. 0 is silent.",
    "keys": "Which keyboard key plays which lane, for playing without a kit. Enter to change.",
}


class SettingsScreen(Screen):
    pad_keys = pads.MENU_KEYS
    background_music = True

    def __init__(self, screen: pygame.Surface, config: Config) -> None:
        self.original = Settings.from_config(config)
        self.values = self.original.copy()
        self.rows = tuple(r for r in ROWS if r != "fail" or features.enabled("stage_failure"))
        self.row = 0
        self.keys_open = False  # editing the key map
        self.lane = 0
        self.capturing = False  # waiting for the key to bind
        self.quit_requested = False
        self._message = ""
        self._message_until = 0.0
        super().__init__(screen, config)

    def arrange(self) -> None:
        self.backdrop = theme.Backdrop(self.screen.get_size())

    # -- editing ------------------------------------------------------------

    def show_message(self, message: str, seconds: float = 4.0) -> None:
        self._message = message
        self._message_until = time.perf_counter() + seconds

    @property
    def changes(self) -> dict:
        return self.values.changes(self.original)

    def adjust(self, direction: int, big: bool = False) -> None:
        name = self.rows[self.row]
        self.sounds.move()
        if name == "offset":
            self.values.step_offset(direction, big)
        elif name == "visual":
            self.values.step_visual_offset(direction, big)
        elif name == "scroll":
            self.values.step_scroll(direction, big)
        elif name == "layout":
            self.values.step_layout(direction)
        elif name == "fail":
            self.values.toggle_failure()
        elif name == "motion":
            self.values.toggle_motion()
        elif name == "diag":
            self.values.toggle_diagnostics()
        elif name == "updates":
            self.values.toggle_updates()
        elif name == "video":
            self.values.step_song_video(direction)
        elif name == "bright":
            self.values.step_video_brightness(direction, big)
        elif name in VOLUME_ROWS:
            self.values.step_volume(VOLUME_ROWS[name], direction, big)
        elif name == "hitmode":
            self.values.step_hit_sounds(direction)
        elif name == "kit":
            self.values.step_drum_kit(direction)

    def bind(self, key: int) -> None:
        """The key pressed while waiting for a lane's new key."""
        name = pygame.key.name(key)
        try:
            note = self.values.assign(LANES[self.lane], name)
        except ValueError as exc:
            self.show_message(f"Not that one: {exc}.")
            self.sounds.deny()
            return
        self.capturing = False
        self.sounds.select()
        self.show_message(f"{LANES[self.lane].replace('_', ' ')} is now {name}"
                          + (f" ({note}, now unbound)" if note else ""))  # fmt: skip

    def _keys_event(self, key: int) -> None:
        if self.capturing:
            if key == pygame.K_ESCAPE:
                self.capturing = False
                self.sounds.back()
            else:
                self.bind(key)
        elif key == pygame.K_ESCAPE:
            self.keys_open = False
            self.sounds.back()
        elif key == pygame.K_UP:
            self.lane = (self.lane - 1) % len(LANES)
            self.sounds.move()
        elif key == pygame.K_DOWN:
            self.lane = (self.lane + 1) % len(LANES)
            self.sounds.move()
        elif key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            self.capturing = True
            self.sounds.select()
        elif key in (pygame.K_BACKSPACE, pygame.K_DELETE):
            self.values.clear(LANES[self.lane])
            self.sounds.back()

    # -- the mouse ----------------------------------------------------------

    def _step(self, delta: int) -> None:
        """Up or down one row, or one lane on the keys page (not while one is being set)."""
        if self.capturing:
            return
        if self.keys_open:
            self.lane = (self.lane + delta) % len(LANES)
        else:
            self.row = (self.row + delta) % len(self.rows)
        self.sounds.move()

    def _hover(self, event: pygame.event.Event) -> None:
        tag = self.hover(event)
        if self.capturing or not isinstance(tag, tuple):
            return
        if tag[0] == "row" and not self.keys_open and tag[1] != self.row:
            self.row = tag[1]
            self.sounds.move()
        elif tag[0] == "lane" and self.keys_open and tag[1] != self.lane:
            self.lane = tag[1]
            self.sounds.move()

    def _click(self, event: pygame.event.Event) -> bool:
        """Act on a click. True means leave the screen."""
        tag = self.hover(event)
        if event.button == 3 or tag == "back":
            if self.capturing or self.keys_open:
                self._keys_event(pygame.K_ESCAPE)
            else:
                return True
            return False
        if not isinstance(tag, tuple):
            return False
        kind, i = tag
        if self.keys_open:
            if kind == "lane" and not self.capturing:
                if i == self.lane:
                    self._keys_event(pygame.K_RETURN)  # a click on the chosen lane sets its key
                else:
                    self.lane = i
                    self.sounds.move()
            return False
        if kind in ("dec", "inc"):
            self.row = i
            self.adjust(-1 if kind == "dec" else 1)
        elif kind == "row":
            if i != self.row:
                self.row = i
                self.sounds.move()
            elif self.rows[i] == "keys":
                self.keys_open = True
                self.sounds.select()
            elif self.rows[i] in ("motion", "diag", "updates"):
                self.adjust(1)
        return False

    def run(self, max_seconds: float | None = None) -> dict:
        """Show the screen until the player leaves. Returns the sections to save
        (empty if nothing changed)."""
        clock = pygame.time.Clock()
        started = time.perf_counter()
        pygame.key.set_repeat(350, 45)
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
                    elif event.type == pygame.KEYDOWN:
                        key = event.key
                        if self.keys_open:
                            self._keys_event(key)
                        elif key == pygame.K_ESCAPE:
                            running = False
                            self.sounds.back()
                        elif key == pygame.K_UP:
                            self.row = (self.row - 1) % len(self.rows)
                            self.sounds.move()
                        elif key == pygame.K_DOWN:
                            self.row = (self.row + 1) % len(self.rows)
                            self.sounds.move()
                        elif key in (pygame.K_LEFT, pygame.K_RIGHT):
                            self.adjust(
                                -1 if key == pygame.K_LEFT else 1,
                                bool(event.mod & pygame.KMOD_SHIFT),
                            )
                        elif key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
                            if self.rows[self.row] == "keys":
                                self.keys_open = True
                                self.sounds.select()
                            else:
                                self.adjust(1)
                    elif event.type == pygame.MOUSEMOTION:
                        self._hover(event)
                    elif event.type == pygame.MOUSEWHEEL and event.y:
                        self._step(-1 if event.y > 0 else 1)
                    elif (
                        event.type == pygame.MOUSEBUTTONDOWN
                        and event.button in (1, 3)
                        and self._click(event)
                    ):
                        running = False
                        self.sounds.back()
                self.draw(wall)
                self.present()
                clock.tick(60)
                if max_seconds is not None and wall - started >= max_seconds:
                    running = False
        finally:
            pygame.key.set_repeat()
        return self.changes

    # -- drawing ------------------------------------------------------------

    def value_text(self, name: str) -> str:
        v = self.values
        return {
            "offset": f"{v.offset_ms:+d} ms",
            "visual": f"{v.visual_offset_ms:+d} ms",
            "scroll": f"{v.scroll_seconds:.1f} s",
            "layout": v.layout.title(),
            "fail": "On" if v.stage_failure else "Off",
            "motion": "On" if v.reduce_motion else "Off",
            "diag": "On" if v.diagnostics else "Off",
            "updates": "On" if v.check_updates else "Off",
            "video": v.song_video.title(),
            "bright": f"{v.video_brightness}%",
            "music": f"{v.music_volume}%",
            "click": f"{v.click_volume}%",
            "hits": f"{v.hit_volume}%",
            "hitmode": v.hit_sounds.title(),
            "kit": v.drum_kit.title(),
            "menu": f"{v.menu_volume}%",
            "keys": f"{len(v.keyboard)} keys",
        }[name]

    def draw(self, now: float) -> None:
        screen, text, px = self.screen, self.text, self.px
        self.zones.clear()
        self.backdrop.draw(screen, 0.0 if self.config.reduce_motion else now)
        if self.keys_open:
            title = "KEYBOARD KEYS"
            hint = "Up Down lane    Enter set key    Backspace unbind    Esc back"
            if self.capturing:
                hint = "Press the new key    Esc cancel"
        else:
            title = "SETTINGS"
            hint = "Up Down setting    Left Right change    Shift bigger steps    Esc save and back"
        notice = None
        if self._message and time.perf_counter() < self._message_until:
            notice = (self._message, theme.YELLOW)
        plate, content = chrome.screen_frame(screen, text, title, hint, notice=notice)
        self.zones.add(plate, "back")
        # The list on the left; what the chosen row does in a panel beside it, or below it.
        list_w = min(px(ROW_W), content.width)
        side = content.width - list_w - px(24)
        if side < px(300):
            list_w, side = content.width, 0
        if self.keys_open:
            self._draw_keys(pygame.Rect(content.left, content.top, list_w, content.height))
        else:
            help_h = 0 if side else px(84)
            rows = pygame.Rect(content.left, content.top, list_w, content.height - help_h)
            self._draw_rows(rows, now)
            words = HELP[self.rows[self.row]]
            if self.rows[self.row] in ("video", "bright") and video.ffmpeg_path() is None:
                words = "FFmpeg was not found, so videos cannot play. Install it to use this."
            if side:
                room = pygame.Rect(content.right - side, content.top, side, content.height)
                chrome.help_panel(screen, text, room, LABELS[self.rows[self.row]].upper(), words)
            else:
                y = rows.bottom + px(8)
                art.plate(screen, pygame.Rect(content.left, y - px(4), list_w, px(84)), text.scale)
                for line in wrap(words, text.font(ui.CAPTION + 2), list_w - px(24))[:3]:
                    text.draw(screen, line, ui.CAPTION + 2, (content.left + px(12), y), ui.TEXT)
                    y += px(26)

    def _draw_rows(self, area: pygame.Rect, now: float) -> None:
        screen, text, px = self.screen, self.text, self.px
        # All the rows have to fit: shrink them (and their text) on a short window.
        step = min(px(ROW_H + ROW_GAP), area.height // len(self.rows))
        row_h = max(px(26), step - px(6))
        size = ui.BODY if row_h >= px(40) else ui.CAPTION + 2
        y = area.top
        for i, name in enumerate(self.rows):
            chosen = i == self.row
            rect = pygame.Rect(area.left + (px(SLIDE) if chosen else 0), y, area.width - px(SLIDE),
                               row_h)  # fmt: skip
            x = chrome.list_row(screen, text, rect, chosen)
            self.zones.add(rect, ("row", i))
            color = chrome.row_ink(chosen)
            text.draw(screen, LABELS[name].upper(), size, (x, rect.centery), color, "midleft",
                      display=True)  # fmt: skip
            value = self.value_text(name)
            arrows = name not in ("motion", "fail", "diag", "updates", "keys")
            vx = rect.right - px(22)
            shown = text.draw(
                screen,
                value,
                size,
                (vx - (px(24) if arrows else 0), rect.centery),
                chrome.row_ink(chosen, strong=False),
                "midright",
                display=True,
            )
            if arrows and chosen:
                for tip, side in ((vx, 1), (shown.left - px(10), -1)):
                    d = px(7)
                    pts = [(tip, rect.centery), (tip - side * d, rect.centery - d),
                           (tip - side * d, rect.centery + d)]  # fmt: skip
                    pygame.draw.polygon(screen, art.ORANGE, pts)
                    hit = pygame.Rect(0, 0, px(34), rect.h)
                    hit.center = (tip - side * px(5), rect.centery)
                    self.zones.add(hit, ("inc" if side == 1 else "dec", i))
            y += step

    def _draw_keys(self, area: pygame.Rect) -> None:
        screen, text, px = self.screen, self.text, self.px
        step = min(px(46), area.height // len(LANES))
        for i, lane in enumerate(LANES):
            chosen = i == self.lane
            rect = pygame.Rect(area.left + (px(SLIDE) if chosen else 0), area.top + i * step,
                               area.width - px(SLIDE), step - px(6))  # fmt: skip
            x = chrome.list_row(screen, text, rect, chosen, ui.LANE_COLORS[lane])
            self.zones.add(rect, ("lane", i))
            pygame.draw.circle(screen, ui.LANE_COLORS[lane], (x + px(4), rect.centery), px(6))
            label = lane.replace("_", " ").title()
            text.draw(screen, label, ui.CAPTION + 2, (x + px(20), rect.centery),
                      chrome.row_ink(chosen), "midleft")  # fmt: skip
            if chosen and self.capturing:
                shown, color = "press a key...", ui.INK_HOT
            else:
                keys = self.values.keys_for(lane)
                shown, color = (
                    (", ".join(keys) if keys else "not bound"),
                    ui.INK if keys else ui.INK_DIM,
                )
            room = rect.width - px(220)
            text.draw(screen, text.fit(shown, ui.CAPTION + 2, room), ui.CAPTION + 2,
                      (rect.right - px(22), rect.centery), color, "midright")  # fmt: skip
