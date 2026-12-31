"""A run as a video to lay over your own footage: the lanes, notes, combo and
score, and nothing else.

The frames are not captured while you play. They are drawn afterwards from what
you hit and when, so playing costs nothing and no frame is ever dropped. FFmpeg
writes the file, either with a transparent background (QuickTime Animation) or on black,
for editors that cannot read transparency and use a "screen" blend instead.
"""

from __future__ import annotations

import contextlib
import os
import re
import subprocess
import tempfile
import time
import wave
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import ClassVar

import numpy as np
import pygame

from drumgame.chart.model import Chart, TimedNote
from drumgame.config import Config
from drumgame.game import art, chrome, ui
from drumgame.game.audio import build_program
from drumgame.game.highway import Highway
from drumgame.game.judge import Judge
from drumgame.game.kit import Kit
from drumgame.game.metronome import Click
from drumgame.game.sounds import SoundBank
from drumgame.game.video import ffmpeg_path
from drumgame.lanes import Layout

SIZE = (1920, 1080)
FPS = 60
LANE_W = 58  # design pixels, as on the play screen
CARD_W = 300
MARGIN = 16
SLICE_S = 0.05  # encoding done between two redraws of the window

SIDES = ("right", "left", "middle")
BACKGROUNDS = ("clear", "black")
SOUNDS = ("all", "drums", "song", "clicks")
LABELS = {
    "right": "Right", "left": "Left", "middle": "Middle",
    "clear": "Transparent (.mov)", "black": "Black (.mp4)",
    "all": "Song and drums", "drums": "Drums only", "song": "Song only",
    "clicks": "Count-in only",
}  # fmt: skip
HELP = {
    "clear": "Put it on a track above your video",
    "black": "Put it above your video and blend with Screen",
}


@dataclass(frozen=True)
class Options:
    side: str = "right"
    background: str = "clear"
    sound: str = "all"


@dataclass
class Run:
    """What is needed to draw a performance again."""

    chart: Chart
    notes: Sequence[TimedNote]  # as played: layout applied, in time order
    grid: Sequence[tuple[float, bool]]
    layout: Layout
    hits: Sequence[tuple[float, str]]  # (song time, lane)
    lead_in: float
    end: float  # song time the video stops at
    clicks: Sequence[Click]  # the count-in
    music: np.ndarray | None = None
    kit: dict | None = None  # the song's own drum sounds


def videos_dir() -> Path:
    return Path.home() / "DrumFreaks" / "videos"


def file_name(title: str, background: str, when: time.struct_time | None = None) -> str:
    safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", title).strip(" .")[:60] or "song"
    stamp = time.strftime("%Y-%m-%d %H-%M-%S", when or time.localtime())
    return f"{safe} {stamp}{'.mov' if background == 'clear' else '.mp4'}"


class Painter:
    """Draws the run at any moment. Moments must be asked for in order."""

    def __init__(
        self, run: Run, config: Config, options: Options, size: tuple[int, int] = SIZE
    ) -> None:
        self.run = run
        self.options = options
        self.text = ui.Text(ui.fit_scale(*size, config.ui_scale))
        px = self.text.px
        width = min(px(LANE_W) * len(run.layout.lanes), size[0] - px(CARD_W) - 3 * px(MARGIN))
        left = {
            "left": px(MARGIN),
            "middle": (size[0] - width) // 2,
            "right": size[0] - width - px(MARGIN),
        }[options.side]
        rect = pygame.Rect(left, 0, width, size[1])
        self.highway = Highway(
            rect, run.layout, run.notes, config.scroll_seconds, self.text,
            {}, config.reduce_motion,
        )  # fmt: skip
        self.highway.see_through = options.background == "clear"
        # The score sits beside the lanes, on the side with the room.
        x = (
            rect.right + px(MARGIN)
            if options.side == "left"
            else rect.left - px(CARD_W) - px(MARGIN)
        )
        self.card = pygame.Rect(x, px(MARGIN), px(CARD_W), px(176))
        self.surface = pygame.Surface(size, pygame.SRCALPHA)
        self.judge = Judge(run.notes, config.windows)
        self._next = 0

    def frame(self, now: float) -> pygame.Surface:
        hits = self.run.hits
        while self._next < len(hits) and hits[self._next][0] <= now:
            t, lane = hits[self._next]
            self._next += 1
            res = self.judge.hit(lane, t)
            self.highway.register(lane, res.judgement, t, res.delta_s)
        for res in self.judge.update(now):
            self.highway.register(res.lane, res.judgement, now)
        clear = self.options.background == "clear"
        self.surface.fill((0, 0, 0, 0 if clear else 255))
        self.highway.draw(
            self.surface,
            now,
            now,
            self.judge.results,
            self.run.grid,
            self.judge.stats.combo,
        )
        self._draw_card()
        return self.surface

    def _draw_card(self) -> None:
        text, px, stats = self.text, self.text.px, self.judge.stats
        inner = art.panel(self.surface, self.card, text.scale, accent=art.GOLD)
        title = text.fit(self.run.chart.title, ui.BODY, inner.w - px(16), True)
        text.draw(self.surface, title, ui.BODY, (inner.centerx, inner.top + px(16)), ui.TEXT,
                  "center", display=True)  # fmt: skip
        ui.fancy(self.text, self.surface, str(stats.score).rjust(7, "0"), 66,
                 (inner.centerx, inner.top + px(68)), ui.CHROME_FILL, anchor="center",
                 tabular=True, outline=ui.WELL)  # fmt: skip
        judged = stats.perfect + stats.good + stats.miss
        accuracy = f"{stats.accuracy * 100:.1f}%" if judged else "--"
        line = f"ACCURACY {accuracy}    MAX COMBO {stats.max_combo}"
        text.draw(self.surface, text.fit(line, ui.CAPTION, inner.w - px(16)), ui.CAPTION,
                  (inner.centerx, inner.bottom - px(20)), ui.TEXT, "center")  # fmt: skip


def soundtrack(run: Run, config: Config, sound: str) -> np.ndarray:
    """(frames, 2) int16 from song time -lead_in to the end. The count-in is
    always there: it is what you line your own footage up with."""
    rate = config.sample_rate
    offset = (run.chart.audio.offset_ms if run.chart.audio else 0.0) / 1000
    program = build_program(
        rate,
        run.lead_in,
        run.clicks,
        run.music if sound in ("all", "song") else None,
        offset,
        config.music_volume / 100,
        config.click_volume / 100,
    )
    total = round((run.lead_in + run.end) * rate)
    mix = np.zeros((total, 2), dtype=np.float32)
    n = min(total, len(program))
    mix[:n] = program[:n]
    if sound in ("all", "drums"):
        synth = SoundBank(rate)
        kit = Kit(run.kit or {}, run.notes)
        gain = np.float32(config.hit_volume / 100)
        for t, lane in run.hits:
            pcm = kit.sound(lane, t) if config.drum_kit == "song" else None
            if pcm is None:
                pcm = synth.get(lane)
            at = max(0, round((t + run.lead_in) * rate))
            n = min(len(pcm), total - at)
            if n > 0:
                mix[at : at + n] += pcm[:n] * gain
    return np.clip(np.round(mix), -32768, 32767).astype(np.int16)


def command(ffmpeg: str, size: tuple[int, int], sound: Path, out: Path, clear: bool) -> list[str]:
    """Raw RGBA frames on stdin, plus the sound file, into `out`."""
    codec = (
        # QuickTime Animation: lossless with transparency, a sixth the size of
        # ProRes 4444 for flat drawing like this, and much quicker to write
        ["-c:v", "qtrle", "-pix_fmt", "argb", "-c:a", "pcm_s16le", "-f", "mov"]
        if clear
        else ["-vf", "scale=out_color_matrix=bt709", "-colorspace", "bt709",
              "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
              "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-f", "mp4"]
    )  # fmt: skip
    return [
        ffmpeg, "-v", "error", "-y",
        "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{size[0]}x{size[1]}", "-r", str(FPS),
        "-i", "pipe:0", "-i", f"file:{sound}", *codec, f"file:{out}",
    ]  # fmt: skip


class Export:
    """One video being written, a few frames at a time, so the window stays alive."""

    def __init__(
        self,
        run: Run,
        config: Config,
        options: Options,
        folder: Path | None = None,
        size: tuple[int, int] = SIZE,
        ffmpeg: str | None = None,
    ) -> None:
        """Raises OSError if FFmpeg is missing or the folder cannot be written."""
        ffmpeg = ffmpeg or ffmpeg_path()
        if ffmpeg is None:
            raise OSError("Making a video needs FFmpeg. Install it from ffmpeg.org.")
        folder = folder or videos_dir()
        folder.mkdir(parents=True, exist_ok=True)
        self.path = folder / file_name(run.chart.title, options.background)
        self._part = self.path.with_name(self.path.name + ".part")
        self.painter = Painter(run, config, options, size)
        self.lead_in = run.lead_in
        self.total = max(1, round((run.lead_in + run.end) * FPS))
        self.written = 0
        self.done = False
        self.error = ""
        self._temp = tempfile.TemporaryDirectory(prefix="drumgame-video-")
        sound = Path(self._temp.name) / "sound.wav"
        with wave.open(str(sound), "wb") as f:
            f.setnchannels(2)
            f.setsampwidth(2)
            f.setframerate(config.sample_rate)
            f.writeframes(soundtrack(run, config, options.sound).tobytes())
        self._log = Path(self._temp.name) / "ffmpeg.log"
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        with self._log.open("wb") as log:
            self._process = subprocess.Popen(
                command(ffmpeg, size, sound, self._part, options.background == "clear"),
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=log,
                creationflags=flags,
            )

    @property
    def progress(self) -> float:
        return self.written / self.total

    def step(self, budget_s: float = SLICE_S) -> None:
        """Write frames for about `budget_s`; finish the file after the last one."""
        if self.done or self.error:
            return
        pipe = self._process.stdin
        assert pipe is not None
        stop = time.perf_counter() + budget_s
        try:
            while self.written < self.total:
                surface = self.painter.frame(self.written / FPS - self.lead_in)
                pipe.write(pygame.image.tobytes(surface, "RGBA"))
                self.written += 1
                if time.perf_counter() >= stop:
                    return
            pipe.close()
            if self._process.wait() != 0:
                return self._fail()
            os.replace(self._part, self.path)
        except OSError:  # FFmpeg went away, or the disk is full
            return self._fail()
        self.done = True
        self._temp.cleanup()

    def cancel(self) -> None:
        """Stop and remove the half-written file."""
        if self.done:
            return
        self._process.kill()
        self._process.wait()
        if self._process.stdin is not None:
            with contextlib.suppress(OSError):
                self._process.stdin.close()
        self._part.unlink(missing_ok=True)
        self._temp.cleanup()

    def _fail(self) -> None:
        try:
            lines = self._log.read_text("utf-8", "replace").strip().splitlines()
        except OSError:
            lines = []
        self.cancel()
        self.error = lines[-1] if lines else "FFmpeg could not write the video"


class ExportPanel:
    """The card over the results screen: choose, then watch it being made."""

    ROWS = ("side", "background", "sound")
    NAMES: ClassVar[dict[str, str]] = {
        "side": "Lanes on the",
        "background": "Background",
        "sound": "Sound",
    }
    CHOICES: ClassVar[dict[str, tuple[str, ...]]] = {
        "side": SIDES,
        "background": BACKGROUNDS,
        "sound": SOUNDS,
    }

    def __init__(self, run: Run, config: Config, folder: Path | None = None) -> None:
        self.run = run
        self.config = config
        self.folder = folder
        self.options = Options()
        self.row = 0
        self.export: Export | None = None
        self.message = ""
        self.closed = False
        self._rects: list[pygame.Rect] = []

    @property
    def busy(self) -> bool:
        return self.export is not None and not self.export.done and not self.export.error

    def key(self, key: int) -> None:
        if key == pygame.K_ESCAPE:
            if self.busy:
                self.close()
                return
            self.closed = True
        elif self.busy:
            return
        elif self.export is not None:  # finished or failed: any choice starts over
            if key in (pygame.K_RETURN, pygame.K_SPACE):
                self.closed = True
        elif key == pygame.K_UP:
            self.row = (self.row - 1) % len(self.ROWS)
        elif key == pygame.K_DOWN:
            self.row = (self.row + 1) % len(self.ROWS)
        elif key in (pygame.K_LEFT, pygame.K_RIGHT):
            self._change(self.row, 1 if key == pygame.K_RIGHT else -1)
        elif key in (pygame.K_RETURN, pygame.K_SPACE):
            self.start()

    def click(self, pos: tuple[int, int]) -> None:
        if self.busy:
            return
        if self.export is not None:
            self.closed = True
            return
        for i, rect in enumerate(self._rects):
            if rect.collidepoint(pos):
                if i == len(self.ROWS):
                    self.start()
                else:
                    self.row = i
                    self._change(i, 1)

    def _change(self, row: int, step: int) -> None:
        name = self.ROWS[row]
        choices = self.CHOICES[name]
        value = choices[(choices.index(getattr(self.options, name)) + step) % len(choices)]
        self.options = replace(self.options, **{name: value})
        self.message = ""

    def start(self) -> None:
        try:
            self.export = Export(self.run, self.config, self.options, self.folder)
        except OSError as exc:
            self.message = str(exc)

    def step(self) -> None:
        if self.export is not None:
            self.export.step()

    def close(self) -> None:
        if self.export is not None:
            self.export.cancel()
        self.closed = True

    def draw(self, screen: pygame.Surface, text: ui.Text) -> None:
        px = text.px
        shade = pygame.Surface(screen.get_size(), pygame.SRCALPHA)
        shade.fill((0, 0, 24, 190))
        screen.blit(shade, (0, 0))
        card = pygame.Rect(0, 0, min(px(720), screen.get_width() - px(40)), px(430))
        card.center = screen.get_rect().center
        inner = art.panel(screen, card, text.scale, accent=art.GOLD)
        ui.fancy(text, screen, "MAKE VIDEO", ui.SCORE, (inner.centerx, inner.top + px(48)),
                 anchor="center")  # fmt: skip
        self._rects = []
        if self.export is None:
            self._draw_choices(screen, text, inner)
        else:
            self._draw_progress(screen, text, inner, self.export)

    def _line(
        self, screen: pygame.Surface, text: ui.Text, words: str, inner: pygame.Rect, y: int,
        color: ui.Color = ui.TEXT,
    ) -> None:  # fmt: skip
        words = text.fit(words, ui.CAPTION, inner.w - text.px(24))
        text.draw(screen, words, ui.CAPTION, (inner.centerx, y), color, "center")

    def _draw_choices(self, screen: pygame.Surface, text: ui.Text, inner: pygame.Rect) -> None:
        px = text.px
        y = inner.top + px(96)
        for i, name in enumerate(self.ROWS):
            row = pygame.Rect(inner.left + px(16), y, inner.w - px(32), px(46))
            if i == self.row:
                pygame.draw.rect(screen, ui.WELL, row, border_radius=px(6))
                pygame.draw.rect(screen, art.GOLD, row, max(1, px(2)), border_radius=px(6))
            text.draw(screen, self.NAMES[name], ui.BODY, (row.left + px(16), row.centery),
                      ui.TEXT_DIM, "midleft")  # fmt: skip
            value = LABELS[getattr(self.options, name)]
            text.draw(screen, f"<  {value}  >", ui.BODY, (row.right - px(16), row.centery),
                      ui.TEXT, "midright")  # fmt: skip
            self._rects.append(row)
            y += px(52)
        self._line(screen, text, HELP[self.options.background], inner, y + px(14), ui.ACCENT)
        button = pygame.Rect(0, y + px(36), px(260), px(54))
        button.centerx = inner.centerx
        art.button(screen, button, art.ORANGE, text.scale, True, 24)
        ui.fancy(text, screen, "START", ui.TITLE, button.center, ui.CHROME_FILL, "center")
        self._rects.append(button)
        if self.message:
            self._line(screen, text, self.message, inner, button.bottom + px(18), ui.WARN)
        else:
            chrome.key_hints_block(screen, text, "Enter start    Esc back",
                                   (inner.centerx, button.bottom + px(22)), inner.w, px(30),
                                   "center", ui.TEXT, always=True)  # fmt: skip

    def _draw_progress(
        self, screen: pygame.Surface, text: ui.Text, inner: pygame.Rect, export: Export
    ) -> None:
        px = text.px
        mid = inner.top + px(170)
        if export.error:
            self._line(screen, text, "The video could not be made", inner, mid, ui.WARN)
            self._line(screen, text, export.error, inner, mid + px(34))
            hint = "Enter back"
        elif export.done:
            self._line(screen, text, "Saved", inner, mid - px(20), ui.OK)
            self._line(screen, text, export.path.name, inner, mid + px(16))
            self._line(screen, text, f"in {export.path.parent}", inner, mid + px(46), ui.TEXT_DIM)
            hint = "Enter back"
        else:
            bar = pygame.Rect(inner.left + px(40), mid, inner.w - px(80), px(30))
            art.well(screen, bar, text.scale)
            fill = bar.inflate(-px(8), -px(8))
            fill.width = round(fill.width * export.progress)
            pygame.draw.rect(screen, art.GOLD, fill)
            self._line(screen, text, f"{export.progress:.0%}", inner, bar.bottom + px(30))
            hint = "Esc cancel"
        chrome.key_hints_block(screen, text, hint, (inner.centerx, inner.bottom - px(36)),
                               inner.w, px(30), "center", ui.TEXT, always=True)  # fmt: skip
