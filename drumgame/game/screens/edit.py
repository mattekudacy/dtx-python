"""The chart editor: a grid of drums against bars."""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import pygame

from drumgame.chart.timing import beat_grid
from drumgame.config import Config
from drumgame.editor import Editor, copy_path
from drumgame.game import art, chrome, theme, ui
from drumgame.game.audio import AudioEngine
from drumgame.game.clock import SongClock
from drumgame.game.metronome import render_click_track
from drumgame.game.screens.base import Screen
from drumgame.lanes import LANES
from drumgame.recorder import SNAPS

GRIDS = tuple((name, steps) for name, steps in SNAPS if steps)
DEFAULT_GRID = 2  # sixteenths
BARS_SHOWN = 2
RING_S = 1.0  # how long after the last bar playing goes on
LABEL_W = 110
GHOST_GAIN = 0.45
KEYS = (
    "Enter note    G ghost    S snap    L loop    C click    [ ] tempo    "
    "- audio sooner    = audio later    Ctrl+Z undo    Ctrl+Y redo    PgUp PgDn bars"
)


def _add(out: np.ndarray, pcm: np.ndarray, at: int) -> None:
    """Mix `pcm` into `out` from frame `at`, as far as it fits."""
    if at < 0:
        pcm, at = pcm[-at:], 0
    n = min(len(pcm), len(out) - at)
    if n > 0:
        mixed = out[at : at + n].astype(np.int32) + pcm[:n]
        out[at : at + n] = np.clip(mixed, -32768, 32767)


class EditScreen(Screen):
    def __init__(
        self,
        screen: pygame.Surface,
        config: Config,
        editor: Editor,
        source: Path | None,
        songs_dir: Path,
        audio: AudioEngine | None = None,
        music: np.ndarray | None = None,
        samples: dict[str, np.ndarray] | None = None,
    ) -> None:
        """`music` is the chart's decoded backing track and `samples` its own drum
        sounds, by name."""
        self.editor = editor
        self.source = source
        self.songs_dir = songs_dir
        self.audio = audio
        self.music = music
        self.samples = samples or {}
        self._gained: dict[tuple[int, float], np.ndarray] = {}
        self._clicks: dict[bool, np.ndarray] = {}
        self.target: Path | None = None  # where this session saves, once it has
        self.saved: Path | None = None
        self.tick = 0
        self.lane = LANES.index("snare")
        self.grid = DEFAULT_GRID
        self.playing = False
        self.loop = False
        self.click = True
        self.clock = SongClock(config.audio_offset_s)
        self.span: tuple[float, float] = (0.0, 0.0)  # song seconds being played
        self.message = ""
        self.leaving = False  # asked once, with changes unsaved
        self.done = False
        self.quit_requested = False
        self._bars: list[tuple[int, int]] | None = None
        super().__init__(screen, config)

    def arrange(self) -> None:
        self.backdrop = theme.Backdrop(self.screen.get_size(), calm=True)

    # -- where things are -----------------------------------------------------

    @property
    def step(self) -> int:
        return max(1, self.editor.resolution // GRIDS[self.grid][1])

    @property
    def bars(self) -> list[tuple[int, int]]:
        if self._bars is None:
            rate = self.audio.sample_rate if self.audio else self.config.sample_rate
            seconds = 0.0
            if self.music is not None:
                seconds = len(self.music) / rate + self.editor.offset_ms / 1000
            self._bars = self.editor.bars(seconds)
        return self._bars

    def bar_of(self, tick: float) -> int:
        for i, (_, end) in enumerate(self.bars):
            if tick < end:
                return i
        return len(self.bars) - 1

    def shown(self) -> list[tuple[int, int]]:
        """The bars on screen: the cursor's, or while playing the playhead's."""
        tick: float = self.tick
        if self.playing and not self.loop:
            tick = self.editor.tempo_map().seconds_to_tick(max(0.0, self.clock.now()))
        first = self.bar_of(tick) // BARS_SHOWN * BARS_SHOWN
        return self.bars[first : first + BARS_SHOWN]

    def move_to(self, tick: float) -> None:
        """Put the cursor on the grid step of its bar nearest `tick`."""
        tick = max(0.0, min(tick, self.bars[-1][1] - 1))
        start, end = self.bars[self.bar_of(tick)]
        steps = max(0, min((end - start - 1) // self.step, round((tick - start) / self.step)))
        self.tick = start + steps * self.step

    def move(self, direction: int) -> None:
        start, end = self.bars[self.bar_of(self.tick)]
        tick = self.tick + direction * self.step
        if tick >= end:
            self.tick = end if end < self.bars[-1][1] else self.tick
        elif tick < start:
            if start > 0:
                self.move_to(start - self.step)
        else:
            self.tick = tick

    def move_bar(self, direction: int) -> None:
        here = self.bar_of(self.tick)
        other = max(0, min(len(self.bars) - 1, here + direction))
        self.move_to(self.bars[other][0] + self.tick - self.bars[here][0])

    # -- editing --------------------------------------------------------------

    def _changed(self) -> None:
        self._bars = None
        self.leaving = False
        if self.playing:  # hear it as it is now
            self.play(max(0.0, self.clock.now()))

    def toggle(self) -> None:
        lane = LANES[self.lane]
        added = self.editor.toggle(self.tick, lane, self.step)
        if added and self.audio is not None and not self.playing:
            self.audio.play_sound(lane, self.config.hit_volume / 100)
        self._changed()

    def ghost(self) -> None:
        self.editor.ghost(self.tick, LANES[self.lane], self.step)
        self._changed()

    def save(self) -> None:
        path = self.target or copy_path(self.source, self.editor.base.title, self.songs_dir)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            self.editor.save(path)
        except OSError as exc:
            self.message = f"Could not save: {exc}"
            return
        self.target = self.saved = path
        self.leaving = False
        self.message = f"Saved as {path.stem}"

    def leave(self) -> None:
        if self.editor.changed and not self.leaving:
            self.leaving = True
            self.message = "Not saved. Ctrl+S saves; Esc again leaves without"
            return
        self.done = True

    # -- playing --------------------------------------------------------------

    def play(self, at: float | None = None) -> None:
        """Play from `at` song seconds (the cursor's). Looping goes round the bars
        shown, and starts them over unless `at` is inside them."""
        tempo_map = self.editor.tempo_map()
        if at is None:
            at = tempo_map.tick_to_seconds(self.tick)
        if self.loop:
            self.span = self._loop_span()
            if not self.span[0] <= at < self.span[1]:
                at = self.span[0]
        else:
            self.span = (at, tempo_map.tick_to_seconds(self.bars[-1][1]) + RING_S)
        self.playing = True
        if self.audio is not None:
            self.audio.load(self.program(self.span[1]), 0.0)
            self.audio.play(round(at * self.audio.sample_rate))
        self.clock.start(at)

    def _loop_span(self) -> tuple[float, float]:
        tempo_map = self.editor.tempo_map()
        first = self.bar_of(self.tick) // BARS_SHOWN * BARS_SHOWN
        shown = self.bars[first : first + BARS_SHOWN]
        return tempo_map.tick_to_seconds(shown[0][0]), tempo_map.tick_to_seconds(shown[-1][1])

    def program(self, end: float) -> np.ndarray:
        """The song, click and notes from the start to `end` seconds. Only what
        sounds is mixed, so that it is quick enough to redo after every edit."""
        assert self.audio is not None
        rate = self.audio.sample_rate
        tempo_map = self.editor.tempo_map()
        out = np.zeros((round(end * rate), 2), np.int16)
        if self.music is not None:  # first in, so it is copied rather than mixed
            song = self._scaled(self.music, self.config.music_volume / 100)
            at = round(self.editor.offset_ms / 1000 * rate)
            song, at = song[max(0, -at) :], max(0, at)
            n = max(0, min(len(song), len(out) - at))
            out[at : at + n] = song[:n]
        if self.click:
            base = self.editor.base
            last = int(tempo_map.seconds_to_tick(end))
            gain = self.config.click_volume / 100
            for beat in beat_grid(base.resolution, base.time_signatures, last):
                at = round(tempo_map.tick_to_seconds(beat.tick) * rate)
                _add(out, self._scaled(self._click(beat.beat == 0), gain), at)
        for note in self.editor.notes.values():
            pcm = self.samples.get(note.sample)
            if pcm is None:
                pcm = self.audio.sound(note.lane)
            gain = self.config.hit_volume / 100 * (GHOST_GAIN if note.ghost else 1.0)
            _add(out, self._scaled(pcm, gain), round(tempo_map.tick_to_seconds(note.tick) * rate))
        return out

    def _click(self, accent: bool) -> np.ndarray:
        if accent not in self._clicks:
            assert self.audio is not None
            pcm = render_click_track([(0.0, accent)], 0.0, self.audio.sample_rate, 2, 0.03)
            self._clicks[accent] = np.frombuffer(pcm, np.int16).reshape(-1, 2)
        return self._clicks[accent]

    def _scaled(self, pcm: np.ndarray, gain: float) -> np.ndarray:
        """`pcm` at `gain`, worked out once."""
        if gain == 1.0:
            return pcm
        key = (id(pcm), gain)
        if key not in self._gained:
            self._gained[key] = np.clip(pcm * np.float32(gain), -32768, 32767).astype(np.int16)
        return self._gained[key]

    def stop(self) -> None:
        if self.audio is not None:
            self.audio.stop()
        self.playing = False

    def update(self) -> None:
        if not self.playing:
            return
        if self.audio is not None:
            for song_time, perf_time in self.audio.drain_observations():
                self.clock.observe(song_time, perf_time)
        if self.loop and self._loop_span() != self.span:  # the cursor went elsewhere
            self.play(self._loop_span()[0])
        elif self.clock.now() >= self.span[1]:
            if self.loop:
                self.play(self.span[0])
            else:
                self.stop()

    # -- input ----------------------------------------------------------------

    def key(self, key: int, mod: int = 0) -> None:
        shift, ctrl = bool(mod & pygame.KMOD_SHIFT), bool(mod & pygame.KMOD_CTRL)
        if key != pygame.K_ESCAPE:
            self.leaving = False
        self.message = ""
        if ctrl:
            if key == pygame.K_s:
                self.save()
            elif key == pygame.K_y or (key == pygame.K_z and shift):
                if self.editor.redo():
                    self._changed()
            elif key == pygame.K_z and self.editor.undo():
                self._changed()
        elif key == pygame.K_ESCAPE:
            self.stop()
            self.leave()
        elif key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            self.toggle()
        elif key == pygame.K_g:
            self.ghost()
        elif key == pygame.K_SPACE:
            if self.playing:
                self.stop()
            else:
                self.play()
        elif key in (pygame.K_LEFT, pygame.K_RIGHT):
            self.move(1 if key == pygame.K_RIGHT else -1)
        elif key in (pygame.K_UP, pygame.K_DOWN):
            self.lane = (self.lane + (1 if key == pygame.K_DOWN else -1)) % len(LANES)
        elif key in (pygame.K_PAGEUP, pygame.K_PAGEDOWN):
            self.move_bar(1 if key == pygame.K_PAGEDOWN else -1)
        elif key == pygame.K_HOME:
            self.tick = 0
        elif key == pygame.K_END:
            last = max((t for t, _ in self.editor.notes), default=0)
            self.move_to(last)
        elif key == pygame.K_s:
            self.grid = (self.grid + (-1 if shift else 1)) % len(GRIDS)
            self.move_to(self.tick)
        elif key == pygame.K_l:
            self.stop()
            self.loop = not self.loop
        elif key == pygame.K_c:
            self.click = not self.click
            self._replay()
        elif key in (pygame.K_LEFTBRACKET, pygame.K_RIGHTBRACKET):
            delta = (0.1 if shift else 1.0) * (1 if key == pygame.K_RIGHTBRACKET else -1)
            self.editor.change_bpm(self.tick, delta)
            self._changed()
        elif key in (pygame.K_MINUS, pygame.K_EQUALS):
            ms = (1 if shift else 10) * (1 if key == pygame.K_EQUALS else -1)
            if self.editor.shift_audio(ms):
                self._changed()
            else:
                self.message = "This chart has no backing track"

    def _replay(self) -> None:
        if self.playing:
            self.play(max(0.0, self.clock.now()))

    def click_at(self, event: pygame.event.Event) -> None:
        tag = self.hover(event)
        if tag == "back":
            self.stop()
            self.leave()
        elif isinstance(tag, tuple) and tag[0] == "cell":
            _, lane, tick = tag
            self.lane, self.tick, self.message = lane, tick, ""
            if event.button == 3:
                self.ghost()
            else:
                self.toggle()

    def handle(self, event: pygame.event.Event) -> None:
        if event.type == pygame.QUIT:
            self.quit_requested = True
            self.stop()
            self.leave()
        elif self.system_event(event):
            pass
        elif event.type == pygame.KEYDOWN:
            self.key(event.key, event.mod)
        elif event.type == pygame.MOUSEWHEEL and event.y:
            self.move_bar(-1 if event.y > 0 else 1)
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button in (1, 3):
            self.click_at(event)

    def run(self, max_seconds: float | None = None) -> Path | None:
        """Edit until the player leaves. Returns the file saved, if any was."""
        clock = pygame.time.Clock()
        started = time.perf_counter()
        pygame.key.set_repeat(300, 45)
        try:
            while not self.done:
                for event in pygame.event.get():
                    self.handle(event)
                self.update()
                self.draw()
                self.present()
                clock.tick(self.config.fps)
                if max_seconds is not None and time.perf_counter() - started >= max_seconds:
                    break
        finally:
            pygame.key.set_repeat()
            self.stop()
        return self.saved

    # -- drawing --------------------------------------------------------------

    def draw(self) -> None:
        screen, text, px = self.screen, self.text, self.px
        self.zones.clear()
        self.backdrop.draw(screen, 0.0)
        hints = "Space play    Ctrl+S save    Left Right step    Up Down drum    Esc back"
        plate, content = chrome.screen_frame(screen, text, "EDIT", hints, always=True)
        self.zones.add(plate, "back")

        bar = self.bar_of(self.tick)
        facts = [
            f"Bar {bar + 1}",
            f"{self.editor.bpm_at(self.tick):g} BPM",
            f"snap {GRIDS[self.grid][0]}",
        ]
        if self.editor.base.audio is not None:
            facts.append(f"audio at {self.editor.offset_ms:+.0f} ms")
        facts += [w for w, on in (("loop", self.loop), ("click", self.click)) if on]
        room = content.right - plate.right - px(16)
        words = text.fit(self.editor.base.title, ui.BODY, room)
        text.draw(screen, words, ui.BODY, (content.right, plate.top + px(14)), ui.TEXT, "midright")
        words = text.fit("    ".join(facts), ui.CAPTION + 2, room)
        text.draw(screen, words, ui.CAPTION + 2, (content.right, plate.top + px(44)), ui.TEXT,
                  "midright")  # fmt: skip

        keys_h = px(30) * len(chrome.hint_lines(text, KEYS, content.width))
        grid = pygame.Rect(content.left, content.top - px(8), content.width,
                           content.height - keys_h - px(4))  # fmt: skip
        self._draw_grid(grid)
        chrome.key_hints_block(screen, text, KEYS, (content.centerx, grid.bottom + px(18)),
                               content.width, px(30), "center", ui.TEXT, True)  # fmt: skip
        if self.message:
            chrome.message(screen, text, self.message, (content.centerx, grid.bottom - px(8)),
                           content.width, anchor="midbottom")  # fmt: skip

    def _draw_grid(self, grid: pygame.Rect) -> None:
        screen, text, px = self.screen, self.text, self.px
        art.panel(screen, grid, text.scale)
        inner = grid.inflate(-px(20), -px(14))
        left, width = inner.left + px(LABEL_W), inner.width - px(LABEL_W)
        row_h = inner.height / len(LANES)
        shown = self.shown()
        first, end = shown[0][0], shown[-1][1]

        def x_of(tick: float) -> int:
            return left + round((tick - first) / (end - first) * width)

        def y_of(row: float) -> int:
            return inner.top + round(row * row_h)

        for i, lane in enumerate(LANES):
            if i == self.lane:
                band = pygame.Rect(inner.left, y_of(i), inner.width, y_of(i + 1) - y_of(i))
                pygame.draw.rect(screen, ui.BEAT_LINE, band, 1)
            text.draw(screen, lane.replace("_", " ").title(), ui.CAPTION,
                      (inner.left + px(4), y_of(i + 0.5)), ui.LANE_COLORS[lane],
                      "midleft")  # fmt: skip
        for start, stop in shown:
            tick = start
            while tick < stop:
                beat = (tick - start) % self.editor.resolution == 0
                thick = max(1, px(3)) if tick == start else 1
                colour = ui.BAR_LINE if tick == start else ui.BEAT_LINE
                if tick == start or beat or width * self.step / (end - first) >= px(9):
                    x = x_of(tick)
                    height = inner.height if beat else round(row_h / 3)
                    pygame.draw.line(screen, colour, (x, inner.top), (x, inner.top + height), thick)
                right = x_of(min(stop, tick + self.step))
                for i in range(len(LANES)):
                    cell = pygame.Rect(
                        x_of(tick), y_of(i), right - x_of(tick), y_of(i + 1) - y_of(i)
                    )
                    self.zones.add(cell.move(-cell.w // 2, 0), ("cell", i, tick))
                tick += self.step
        radius = max(2, min(px(10), round(row_h / 2) - 1))
        for (tick, lane), note in self.editor.notes.items():
            if first <= tick < end:
                pos = (x_of(tick), y_of(LANES.index(lane) + 0.5))
                ring = max(2, px(3)) if note.ghost else 0
                pygame.draw.circle(screen, ui.LANE_COLORS[lane], pos, radius, ring)
        if first <= self.tick < end:
            box = pygame.Rect(0, 0, radius * 2 + px(8), y_of(self.lane + 1) - y_of(self.lane))
            box.center = (x_of(self.tick), y_of(self.lane + 0.5))
            pygame.draw.rect(screen, ui.TEXT, box, max(2, px(2)), border_radius=px(4))
        if self.playing:
            at = self.editor.tempo_map().seconds_to_tick(self.clock.now())
            if first <= at < end:
                pygame.draw.line(screen, ui.TEXT,
                                 (x_of(at), inner.top), (x_of(at), inner.bottom),
                                 max(2, px(2)))  # fmt: skip
