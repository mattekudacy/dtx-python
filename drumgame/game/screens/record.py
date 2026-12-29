"""Record a chart: set the tempo, play along, save what you played."""

from __future__ import annotations

import queue
import time
from pathlib import Path

import pygame

from drumgame import recorder
from drumgame.config import Config
from drumgame.game import art, chrome, theme, ui
from drumgame.game.audio import AudioEngine, build_program
from drumgame.game.clock import SongClock
from drumgame.game.screens.base import Screen
from drumgame.input.events import HitEvent
from drumgame.input.keyboard_in import KeyboardInput

COUNT_IN = recorder.BEATS_PER_BAR
MAX_MINUTES = 8  # recording stops by itself here
TAIL_S = 2.0  # and this long after a backing track ends
SHOWN_BARS = 2
ROWS = ("tempo", "snap", "click")


class RecordScreen(Screen):
    def __init__(
        self,
        screen: pygame.Surface,
        config: Config,
        hits: queue.Queue[HitEvent],
        keyboard: KeyboardInput,
        midi_status: str,
        midi_connected: bool,
        songs_dir: Path,
        audio: AudioEngine | None = None,
        backing: Path | None = None,
        music=None,
        bpm: float = 100,
        first_beat_s: float | None = None,
    ) -> None:
        """`backing` is an audio file to play along to, `music` its decoded PCM,
        and `first_beat_s` where its first bar starts (None: at the very start)."""
        self.hits = hits
        self.keyboard = keyboard
        self.midi_status = midi_status
        self.midi_connected = midi_connected
        self.songs_dir = songs_dir
        self.audio = audio
        self.backing = backing
        self.music = music
        self.first_beat_s = first_beat_s
        self.bpm = max(recorder.MIN_BPM, min(recorder.MAX_BPM, bpm))
        self.snap = recorder.DEFAULT_SNAP
        self.click = music is None  # over a backing track the click is off unless asked for
        self.row = 0
        self.state = "setup"  # then "recording", then "done"
        self.takes: list[recorder.Take] = []
        self.clock = SongClock(config.audio_offset_s)
        self.saved: Path | None = None
        self.message = ""
        self.quit_requested = False
        super().__init__(screen, config)

    def arrange(self) -> None:
        self.backdrop = theme.Backdrop(self.screen.get_size(), calm=True)

    @property
    def beat_s(self) -> float:
        return 60.0 / self.bpm

    @property
    def audio_start(self) -> float:
        """Song time at which the backing track starts; follows the tempo."""
        if self.first_beat_s is None:
            return 0.0
        return recorder.audio_start(self.first_beat_s, self.bpm)

    @property
    def length_s(self) -> float:
        if self.music is not None:
            rate = self.audio.sample_rate if self.audio else self.config.sample_rate
            return self.audio_start + len(self.music) / rate + TAIL_S
        return MAX_MINUTES * 60.0

    # -- recording ----------------------------------------------------------

    def start(self) -> None:
        """Count in and record from the top."""
        self._drop_hits()
        self.takes.clear()
        self.message = ""
        self.state = "recording"
        lead_in = COUNT_IN * self.beat_s
        if self.audio is not None:
            beats = int(self.length_s / self.beat_s) + 1 if self.click else 0
            clicks = [(k * self.beat_s, k % COUNT_IN == 0) for k in range(-COUNT_IN, beats)]
            self.audio.load(
                build_program(
                    self.audio.sample_rate, lead_in, clicks, self.music, self.audio_start,
                    self.config.music_volume / 100, self.config.click_volume / 100,
                ),
                lead_in,
            )  # fmt: skip
            self.audio.play()
        self.clock.start(-lead_in)

    def stop(self) -> None:
        if self.audio is not None:
            self.audio.stop()
        self.state = "done"

    def _drop_hits(self) -> None:
        while True:
            try:
                self.hits.get_nowait()
            except queue.Empty:
                return

    def _drain_hits(self) -> None:
        while True:
            try:
                hit = self.hits.get_nowait()
            except queue.Empty:
                return
            self._sound(hit)
            if self.state == "recording":
                t = self.clock.to_song_time(hit.time)
                self.takes.append(recorder.Take(t, hit.lane, hit.velocity))

    def _sound(self, hit: HitEvent) -> None:
        mode = self.config.hit_sounds
        if self.audio is None or mode == "off" or (mode == "keyboard" and hit.source != "keyboard"):
            return
        self.audio.play_sound(hit.lane, self.config.hit_volume / 100)

    def save(self) -> None:
        if not self.notes():
            self.message = "Nothing was played, so there is nothing to save"
            return
        try:
            self.saved = recorder.save(
                self.takes,
                self.songs_dir,
                self.bpm,
                recorder.SNAPS[self.snap][1],
                self.backing,
                audio_start_s=self.audio_start,
            )
        except OSError as exc:
            self.message = f"Could not save: {exc}"

    def notes(self) -> list[tuple[int, str]]:
        """(tick, lane) of the notes as they would be saved."""
        chart = recorder.to_chart(self.takes, "", self.bpm, recorder.SNAPS[self.snap][1])
        return [(n.tick, n.lane) for n in chart.notes]

    # -- input --------------------------------------------------------------

    def adjust(self, direction: int, big: bool = False) -> None:
        name = ROWS[self.row]
        if name == "tempo":
            step = direction * (10 if big else 1)
            self.bpm = max(recorder.MIN_BPM, min(recorder.MAX_BPM, self.bpm + step))
        elif name == "snap":
            self.snap = (self.snap + direction) % len(recorder.SNAPS)
        else:
            self.click = not self.click
        self.sounds.move()

    def key(self, key: int, shift: bool = False) -> bool:
        """Handle a key that runs the screen. False if it is not one (a drum key)."""
        enter = key in (pygame.K_RETURN, pygame.K_KP_ENTER)
        if self.state == "recording":
            if enter:
                self.stop()
            elif key == pygame.K_ESCAPE:
                self.stop()
                self.state = "setup"
            elif key == pygame.K_BACKSPACE:
                self.start()
            else:
                return False
        elif self.state == "done":
            if enter:
                self.save()
            elif key == pygame.K_BACKSPACE:
                self.start()
            elif key == pygame.K_ESCAPE:
                self.state = "setup"
            else:
                return False
        elif enter:
            self.start()
        elif key in (pygame.K_UP, pygame.K_DOWN):
            self.row = (self.row + (1 if key == pygame.K_DOWN else -1)) % len(ROWS)
            self.sounds.move()
        elif key in (pygame.K_LEFT, pygame.K_RIGHT):
            self.adjust(1 if key == pygame.K_RIGHT else -1, shift)
        else:
            return False
        return True

    def run(self, max_seconds: float | None = None) -> Path | None:
        """Run until a recording is saved or the player leaves. Returns its path."""
        clock = pygame.time.Clock()
        started = time.perf_counter()
        running = True
        while running:
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    self.quit_requested = True
                    running = False
                elif self.system_event(event):
                    pass
                elif (
                    event.type == pygame.KEYDOWN
                    and event.key == pygame.K_ESCAPE
                    and (self.state == "setup")
                ):
                    running = False
                elif event.type == pygame.KEYDOWN and self.key(
                    event.key, bool(event.mod & pygame.KMOD_SHIFT)
                ):
                    pass
                elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 3:
                    if self.state == "setup":
                        running = False
                    else:
                        self.key(pygame.K_ESCAPE)
                elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                    if self.hover(event) == "back" and self.state == "setup":
                        running = False
                else:
                    self.keyboard.handle_event(event)

            if self.audio is not None:
                for song_time, perf_time in self.audio.drain_observations():
                    self.clock.observe(song_time, perf_time)
            self._drain_hits()
            now = self.clock.now() if self.state == "recording" else 0.0
            if now >= self.length_s:
                self.stop()
            self.draw(now)
            self.present()
            clock.tick(self.config.fps)
            if self.saved is not None:
                running = False
            if max_seconds is not None and time.perf_counter() - started >= max_seconds:
                running = False
        if self.audio is not None:
            self.audio.stop()
        return self.saved

    # -- drawing ------------------------------------------------------------

    def draw(self, now: float) -> None:
        screen, text = self.screen, self.text
        self.zones.clear()
        self.backdrop.draw(screen, 0.0)
        hints = {
            "setup": "Up Down setting    Left Right change    Enter start    Esc back",
            "recording": "Enter stop    Backspace start over    Esc cancel",
            "done": "Enter save    Backspace record again    Esc discard",
        }[self.state]
        plate, content = chrome.screen_frame(screen, text, "RECORD", hints,
                                             (self.midi_status, self.midi_connected),
                                             always=True)  # fmt: skip
        self.zones.add(plate, "back")
        if self.state == "setup":
            self._draw_setup(content)
        else:
            self._draw_take(content, now)
        if self.message:
            chrome.message(screen, text, self.message,
                           (screen.get_width() // 2, content.bottom), content.width,
                           anchor="midbottom")  # fmt: skip

    def _draw_setup(self, content: pygame.Rect) -> None:
        screen, text, px = self.screen, self.text, self.px
        values = {
            "tempo": f"{self.bpm:g} BPM",
            "snap": recorder.SNAPS[self.snap][0],
            "click": "On" if self.click else "Off",
        }
        labels = {"tempo": "TEMPO", "snap": "SNAP HITS TO", "click": "CLICK"}
        width = min(px(640), content.width)
        y = content.top + px(8)
        for i, name in enumerate(ROWS):
            chosen = i == self.row
            rect = pygame.Rect(content.centerx - width // 2 + (px(18) if chosen else 0), y,
                               width - px(18), px(48))  # fmt: skip
            x = chrome.list_row(screen, text, rect, chosen)
            text.draw(screen, labels[name], ui.BODY, (x, rect.centery), chrome.row_ink(chosen),
                      "midleft", display=True)  # fmt: skip
            text.draw(screen, values[name], ui.BODY, (rect.right - px(22), rect.centery),
                      chrome.row_ink(chosen, strong=False), "midright", display=True)  # fmt: skip
            y += px(58)
        what = "Press Enter, wait for the count of four, and play."
        if self.backing is not None:
            what = f"Playing along to {self.backing.name}. Set its tempo, then press Enter."
        for line in chrome.wrap(what, text.font(ui.BODY), width)[:2]:
            y += px(30)
            text.draw(screen, line, ui.BODY, (content.centerx, y), ui.TEXT, "center")

    def _draw_take(self, content: pygame.Rect, now: float) -> None:
        screen, text, px = self.screen, self.text, self.px
        bar_ticks = recorder.RESOLUTION * recorder.BEATS_PER_BAR
        notes = self.notes()
        if self.state == "done":
            heading = f"{len(notes)} notes recorded"
            last = max((tick for tick, _ in notes), default=0)
            bar = last // bar_ticks
        elif now < 0:
            heading = str(COUNT_IN - int(-now / self.beat_s - 1e-6))
            bar = 0
        else:
            beat = int(now / self.beat_s)
            bar = beat // recorder.BEATS_PER_BAR
            heading = f"Bar {bar + 1}    beat {beat % recorder.BEATS_PER_BAR + 1}"
        ui.fancy(text, screen, heading, ui.TITLE, (content.centerx, content.top + px(24)),
                 anchor="center", tabular=True)  # fmt: skip

        # The last two bars, a row a lane: what will be saved.
        lanes = self.config.layout.lanes
        grid = pygame.Rect(content.left, content.top + px(60), content.width,
                           content.height - px(70))  # fmt: skip
        art.panel(screen, grid, text.scale)
        inner = grid.inflate(-px(24), -px(20))
        names = px(110)
        left, width = inner.left + names, inner.width - names
        row_h = inner.height / len(lanes)
        first = max(0, bar - SHOWN_BARS + 1) * bar_ticks
        span = SHOWN_BARS * bar_ticks

        def x_of(tick: float) -> int:
            return left + round((tick - first) / span * width)

        for beat in range(SHOWN_BARS * recorder.BEATS_PER_BAR + 1):
            x = x_of(first + beat * recorder.RESOLUTION)
            thick = px(3) if beat % recorder.BEATS_PER_BAR == 0 else px(1)
            pygame.draw.line(screen, ui.BAR_LINE if thick > px(1) else ui.BEAT_LINE,
                             (x, inner.top), (x, inner.bottom), max(1, thick))  # fmt: skip
        rows = {}
        for i, lane in enumerate(lanes):
            y = inner.top + round((i + 0.5) * row_h)
            rows[lane] = y
            text.draw(screen, lane.replace("_", " ").title(), ui.CAPTION, (inner.left, y),
                      ui.LANE_COLORS[lane], "midleft")  # fmt: skip
        radius = max(2, min(px(9), round(row_h / 2) - 1))
        for tick, lane in notes:
            shown = self.config.layout.resolve(lane)
            if shown is not None and first <= tick < first + span:
                pygame.draw.circle(screen, ui.LANE_COLORS[lane], (x_of(tick), rows[shown]), radius)
        if self.state == "recording" and now >= 0:
            x = x_of(now / self.beat_s * recorder.RESOLUTION)
            pygame.draw.line(screen, ui.TEXT, (x, inner.top), (x, inner.bottom), max(1, px(2)))
