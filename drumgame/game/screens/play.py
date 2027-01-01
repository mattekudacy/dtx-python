"""The play screen: runs one chart from count-in to results.

Distances in the drawing code are design pixels (the design is 1280 x 720)
and go through `self.px`, so the whole screen scales with the window.
"""

from __future__ import annotations

import queue
import sys
import threading
import time
from bisect import bisect_left, bisect_right
from collections import deque
from collections.abc import Callable
from dataclasses import replace
from functools import partial
from math import ceil
from pathlib import Path

import numpy as np
import pygame

from drumgame import features, history, saved
from drumgame.chart.model import Chart, Cue
from drumgame.chart.simplify import collapse_lanes
from drumgame.chart.timing import beat_grid, chart_tempo_map, resolve_notes, tempo_warnings
from drumgame.config import Config
from drumgame.game import art, chrome, menu_music, pads, pointer, theme, ui, voices
from drumgame.game.audio import AudioEngine, build_program
from drumgame.game.calibration import suggest_shift
from drumgame.game.clock import SongClock
from drumgame.game.diagnostics import Diagnostics
from drumgame.game.failed import FailedScene
from drumgame.game.highway import Highway
from drumgame.game.judge import Judge, Judgement, Stats, grade
from drumgame.game.kit import Kit
from drumgame.game.metronome import click_schedule
from drumgame.game.overlay import ExportPanel, Run
from drumgame.game.practice import Practice, SpeedTrainer
from drumgame.game.report import Report, build_report
from drumgame.game.results_view import (
    LANE_NAMES,
    REVEAL_END,
    STATUS_H,
    draw_results,
    draw_stage_clear,
)
from drumgame.game.routines import Routine, routines
from drumgame.game.screens.base import Screen
from drumgame.game.sticking import STRIP_H, Badges, StickStrip
from drumgame.game.stretch import stretch
from drumgame.game.video import VideoPlayer
from drumgame.input.events import HitEvent
from drumgame.input.keyboard_in import KeyboardInput
from drumgame.progress import seconds_of
from drumgame.replay import Ghost, Replay
from drumgame.settings import OFFSET_RANGE
from drumgame.song_offsets import LIMIT_MS

PICK_BOUNCE_S = 0.25  # one strike on a pad toggles auto-play once, however it rattles
END_PAD_S = 1.5  # after the last note: the stage clear window opens then
SILENCE = 300  # of 32767: quieter than this at the end of a song is silence
COUNT_BEATS = 4  # the count back in after a wait
COUNT_CHANNEL = "count"
CHORD_S = 0.005  # notes this close together are played together
HAT_LANES = ("hihat", "hh_open", "hh_pedal")
CLEAR_S = 3.0  # how long the STAGE CLEAR window stays before the score
RESULTS_LEVEL = 0.7  # of the music volume: the results track is mastered loud
MARGIN = 16
GAP = 12  # between the panels, the highway and the song map
PANEL_W = 262  # the score column on the left
SIDE_W = 300  # the song column on the right
LANE_W = 58  # an average lane
MIN_LANE_W = 40
MAP_W = 50  # the song map standing beside the lanes
GAUGE_H = 38
STRIP_GAP = 8  # between the gauge and the sticking strip over it
TIMING_HISTORY = 24
BANNER_SIDE = 96  # the jacket fits a square this big, beside the title
HUD_FRAME = 6
SCORE_DIGITS = 7
STRETCH_CACHE = 3  # stretched copies of the song kept, most recent first out
NUDGE_MS, NUDGE_BIG_MS = 5, 25  # - and = move a song's music; with Shift
PADS_DONE_S = 2.0  # the last strokes of a song must not dismiss its results
CUE_FADE_S = 0.3  # the sticking on a cue card fades out in this long
MAP_BIN = 6  # height of one song-map row, including its 2 px gap
PRACTICE_KEYS = frozenset(
    (
        pygame.K_LEFTBRACKET,
        pygame.K_h,
        pygame.K_a,
        pygame.K_RIGHTBRACKET,
        pygame.K_1,
        pygame.K_2,
        pygame.K_3,
        pygame.K_w,
        pygame.K_t,
        pygame.K_MINUS,
        pygame.K_EQUALS,
        pygame.K_m,
    )
)
GRADE_COLORS = {"S": ui.JUDGE_COLORS[Judgement.PERFECT], "A": ui.OK, "B": ui.ACCENT,
                "C": ui.WARN, "D": ui.JUDGE_COLORS[Judgement.MISS]}  # fmt: skip


def audible_seconds(music, rate: int) -> float:
    """Where the sound ends: the length without the silence at the back."""
    loud = np.flatnonzero((np.abs(music.astype(np.int32)) > SILENCE).any(axis=1))
    return (int(loud[-1]) + 1) / rate if len(loud) else 0.0


class PlayScreen(Screen):
    def __init__(
        self,
        screen: pygame.Surface,
        chart: Chart,
        config: Config,
        hits: queue.Queue[HitEvent],
        keyboard: KeyboardInput,
        midi_status: str,
        midi_connected: bool = False,
        audio: AudioEngine | None = None,
        music=None,
        banner_path=None,
        speed: float = 1.0,
        start_paused: bool = False,
        trainer: bool = False,
        video_path: Path | None = None,
        kit: dict | None = None,
        wait: bool = False,
        replay: Replay | None = None,
        watch: bool = False,
        past: history.History | None = None,
        song_offset_ms: int = 0,
        save_song_offset: Callable[[int], None] | None = None,
        log_time: Callable[[float], None] | None = None,
        can_fail: bool = False,
    ) -> None:
        """`audio` plays the click and `music` (decoded PCM, see
        `audio.load_music`); without it the game runs silent on the CPU clock.
        `speed` (0.5 to 1) starts in practice mode at that fraction of full speed.
        `start_paused` opens on the pause screen, which lists the practice keys.
        `trainer` arms the speed trainer (T switches it on and off).
        `wait` starts in wait mode (H switches it on and off).
        `replay` is the best stored run: raced as a ghost score, or, with
        `watch`, played back in place of your own hits.
        `past` keeps every run, and weak spots then come from all of them."""
        self.start_paused = start_paused
        self.chart = chart
        self.config = config  # arrange() needs it before Screen.__init__ runs
        self.hits = hits
        self.keyboard = keyboard
        self.midi_status = midi_status
        self.midi_connected = midi_connected
        self.layout = config.layout
        self.video_path = video_path if config.song_video != "off" else None
        self.video_offset = chart.video.offset_ms / 1000 if chart.video else 0.0
        self.video: VideoPlayer | None = None  # made when first drawn, at the right size
        self._frame: pygame.Surface | None = None

        tempo_map = chart_tempo_map(chart)
        self.notes = resolve_notes(collapse_lanes(chart.notes, self.layout), tempo_map)
        self.last_note_time = self.notes[-1].time if self.notes else 0.0
        self.end_time = self.last_note_time + END_PAD_S
        self.kit = Kit(kit or {}, self.notes)
        self._kit_sounds = kit
        self.export_panel: ExportPanel | None = None  # the results screen's Make video
        self.offset_saved = False  # the results screen changed audio.offset_ms
        self.song_offset_ms = 0  # this song's own correction to where its music sits
        self._save_song_offset = save_song_offset
        self._nudged = False  # the music moved during this run
        self._offset_before: float | None = None  # in seconds, while that can be undone
        self._offset_note = ""
        self._keys_beside_kit = False  # keys and pads lag differently: offer no fix
        # The stage is cleared when the song is over, not at its last note.
        self._music_s = 0.0
        if music is not None:
            rate = audio.sample_rate if audio is not None else config.sample_rate
            self._music_s = audible_seconds(music, rate)
        beats = beat_grid(chart.resolution, chart.time_signatures, chart.end_tick)
        self.grid = [(tempo_map.tick_to_seconds(b.tick), b.beat == 0) for b in beats]
        self.bar_times = [t for t, is_bar in self.grid if is_bar]
        self.tempo_times = [tempo_map.tick_to_seconds(t.tick) for t in chart.tempos]
        self.tempo_bpms = [t.bpm for t in chart.tempos]
        self.tempo_changes = (
            tempo_warnings(self.tempo_times, self.tempo_bpms)
            if features.enabled("tempo_warning")
            else []
        )
        self.section_times = [tempo_map.tick_to_seconds(s.tick) for s in chart.sections]
        self.cues = [
            (tempo_map.tick_to_seconds(c.tick), tempo_map.tick_to_seconds(c.at), c)
            for c in chart.cues
        ]
        self.lead_in, clicks = click_schedule(chart, tempo_map)
        self.count_in = [t for t, _ in clicks if t < 0]
        self.banner_src = self._load_banner(banner_path)
        self.audio = audio
        self.music = music
        self.has_music = music is not None
        self._clicks = clicks
        self.finish_time = self._finish_time()
        self._shift_music(song_offset_ms)
        self.practice = Practice(self.bar_times, self.end_time, speed)
        self.notice = ""  # a line shown under the practice status, e.g. after a speed-up
        if trainer:
            self.practice.trainer = SpeedTrainer()
        self.practice.wait = wait
        self.holding: float | None = None  # wait mode: the song time it is stopped at
        self._held: set[int] = set()  # the notes it is waiting for
        self._hold_menu = False  # the player paused while it was waiting
        self._count_from: float | None = None  # wall time the count back in began
        self._stretched: dict[float, object] = {}
        self._prep: tuple[float, threading.Thread] | None = None  # a speed being prepared
        self._prep_error: str | None = None
        self.used_practice = (
            False  # set once speed or a loop was in play; such a run sets no record
        )
        self.auto: set[str] = set()  # lanes the game plays for you
        self.routine: Routine | None = None  # the practice mode moving the loop
        self._routines: list[Routine] = []
        self._own_auto: set[str] = set()  # what `auto` was before a mode took it
        if audio is not None:
            self._load_audio()

        self.key_labels: dict[str, str] = {}
        for key_name, lane in config.keyboard.items():
            shown = self.layout.resolve(lane)
            if shown is not None:
                self.key_labels.setdefault(shown, key_name.upper())

        self.clock = SongClock(config.audio_offset_s, rate=self.practice.speed)
        self.judge = Judge(self.notes, config.windows)
        self.replay = replay
        self.watching = watch and replay is not None
        self.past = past
        # an empty gauge ends the song, if the player has asked for that
        self.can_fail = can_fail and config.stage_failure and features.enabled("stage_failure")
        self.failed = False
        self._failed_wall = 0.0
        self._failed_scene: FailedScene | None = None
        self._log_time = log_time  # for a run with no history: how long was played
        self._kept = False  # this pass is in the history already
        self.picking: set[str] | None = None  # the auto-play card's choice, while it is up
        self._picked_at: dict[str, float] = {}
        self._auto_next = 0  # the first note the game has not looked at yet
        self._pick_rows: list[tuple[pygame.Rect, str]] = []
        self.ghost: Ghost | None = None
        self.recorded: list[tuple[float, str]] = []  # this run's hits, for its own replay
        self._watch_i = 0
        self.deltas: deque[float] = deque(maxlen=TIMING_HISTORY)
        self.diagnostics = Diagnostics()
        self.diagnostics.visible = config.diagnostics
        self._report: Report | None = None
        self._results_still: dict = {}  # the page under the score's big moment
        self._weak: list[tuple[int, int]] = []  # bars to practise, from the last report
        self._weak_i = 0
        self.closed = False  # the window was closed, not just the song left
        self._pad_state, self._pads_from = "", 0.0
        self.finished = False
        self._finish_wall: float | None = (
            None  # when the song ended: the clear window runs from here
        )
        self._results_playing = False  # the engine holds the results music, not the song
        super().__init__(screen, config)

    # -- layout --------------------------------------------------------------

    def arrange(self) -> None:
        """Lay everything out for the current surface."""
        self._failed_scene = None
        w, h = self.screen.get_size()
        px = self.px

        # Left to right: score column, highway, song map, song column; centred
        # if the window is wider. When it is tight the lanes give way first.
        n = len(self.layout.lanes)
        gap, map_w = px(GAP), px(MAP_W)
        panel_w, side_w = px(PANEL_W), px(SIDE_W)
        room = w - 2 * px(MARGIN) - 3 * gap - map_w
        lane_w = min(px(LANE_W), max(px(MIN_LANE_W), (room - panel_w - side_w) // n))
        hw_w = lane_w * n
        side_w = max(px(120), min(side_w, room - panel_w - hw_w))
        left = max(px(MARGIN), (w - (panel_w + hw_w + map_w + side_w + 3 * gap)) // 2)

        hw_rect = pygame.Rect(left + panel_w + gap, 0, hw_w, h)
        # A chart that says which hand to use (the drills do) gets the sticking strip,
        # and the pads move up to make room for it.
        strip_h = px(STRIP_H) if any(n.hand for n in self.notes) else 0
        old = self.highway if hasattr(self, "highway") else None
        self.highway: Highway = Highway(
            hw_rect, self.layout, self.notes, self.config.scroll_seconds, self.text,
            self.key_labels, self.config.reduce_motion, strip_h + px(STRIP_GAP) if strip_h else 0,
        )  # fmt: skip
        if old is not None:
            self.highway.hits.update(old.hits)
            self.highway.autos.update(old.autos)
        top = px(MARGIN)
        # The gauge lies along the foot of the lanes, under the pads.
        self.gauge_rect = pygame.Rect(
            hw_rect.left, h - px(GAUGE_H) - px(10), hw_rect.width, px(GAUGE_H)
        )
        self.strip: StickStrip | None = None
        if strip_h:
            self.strip = StickStrip(
                pygame.Rect(hw_rect.left, self.gauge_rect.top - px(STRIP_GAP) - strip_h,
                            hw_rect.width, strip_h),
                self.text, self.notes, 60 / self.tempo_bpms[0],
            )  # fmt: skip
        self._cue_badges = Badges(self.text)
        self.panel = pygame.Rect(left, top, panel_w, h - 2 * top)
        self.map_rect = pygame.Rect(hw_rect.right + gap, top, map_w, h - 2 * top)
        self.side = pygame.Rect(self.map_rect.right + gap, top, side_w, h - 2 * top)
        track = self._map_track()
        self._map_ahead, self._map_played = self._make_song_map(track.w, track.h)
        self._banner = self._fit_banner(px(BANNER_SIDE))
        self.backdrop = theme.Backdrop((w, h), calm=True)
        self._shade = pygame.Surface((w, h), pygame.SRCALPHA)
        self._shade.fill((*theme.NIGHT, 170))

    def _map_track(self) -> pygame.Rect:
        """The part of the song map's panel its rows fill, between END and START."""
        px = self.px
        return pygame.Rect(self.map_rect.left + px(6), self.map_rect.top + px(34),
                           self.map_rect.w - px(12), self.map_rect.h - px(68))  # fmt: skip

    def _make_song_map(self, width: int, height: int) -> tuple[pygame.Surface, pygame.Surface]:
        """The song standing on end, start at the bottom: a row per moment, as
        long as it is busy, with section starts marked.

        Returns the "still ahead" and "already played" renderings; drawing
        joins them at the playhead.
        """
        px = self.px
        step, gap = max(3, px(MAP_BIN)), max(1, px(2))
        bins = max(1, height // step)
        counts = [0] * bins
        span = self.last_note_time or 1.0
        for n in self.notes:
            counts[min(bins - 1, int(n.time / span * bins))] += 1
        peak = max(counts) or 1
        out = []
        for played in (False, True):
            surf = pygame.Surface((width, height))
            surf.fill(ui.WELL)
            for i, c in enumerate(counts):
                k = c / peak
                hot = ui.mix(theme.SKY, theme.VERMILION, k)
                color = hot if played else ui.mix(ui.WELL, hot, 0.42)
                row = max(px(3), round((width - px(4)) * k)) if c else px(3)
                pygame.draw.rect(surf, color if c else ui.TRACK, pygame.Rect(
                    px(2), height - (i + 1) * step, row, step - gap))  # fmt: skip
            for t in self.section_times:
                y = round((1 - min(max(t / span, 0.0), 1.0)) * (height - px(2)))
                pygame.draw.rect(surf, ui.TEXT, pygame.Rect(width - px(8), y, px(8), px(2)))
            out.append(surf.convert())
        return out[0], out[1]

    @staticmethod
    def _load_banner(path) -> pygame.Surface | None:
        """The chart's banner image, or None. A bad image is not worth failing over."""
        if path is None:
            return None
        try:
            return pygame.image.load(str(path)).convert_alpha()
        except (pygame.error, OSError):
            return None

    def _fit_banner(self, side: int) -> pygame.Surface | None:
        """The banner scaled to fit a `side` x `side` box, keeping its shape."""
        src = self.banner_src
        if src is None:
            return None
        w, h = src.get_size()
        k = side / max(w, h)
        return pygame.transform.smoothscale(src, (max(1, round(w * k)), max(1, round(h * k))))

    def _finish_time(self) -> float:
        if self.music is None:
            return self.end_time
        start = self.chart.audio.offset_ms / 1000 if self.chart.audio else 0.0
        return max(self.end_time, start + self._music_s)

    def _shift_music(self, ms: int) -> None:
        """Play this song's music (and video) `ms` later than its chart says, in
        place of the correction in force."""
        audio = self.chart.audio
        if self.music is None or audio is None:
            return
        change = ms - self.song_offset_ms
        video = self.chart.video
        if video is not None:
            video = replace(video, offset_ms=video.offset_ms + change)
            self.video_offset = video.offset_ms / 1000
        self.chart = replace(
            self.chart, audio=replace(audio, offset_ms=audio.offset_ms + change), video=video
        )
        self.song_offset_ms = ms
        self.finish_time = self._finish_time()

    def nudge_music(self, ms: int) -> None:
        """Move the music by `ms` while the song is up, and remember it."""
        if self.finished or self.failed:
            return
        if self.music is None or self.chart.audio is None:
            self.notice = "This chart has no music to move"
            return
        self._shift_music(max(-LIMIT_MS, min(LIMIT_MS, self.song_offset_ms + ms)))
        self._nudged = True
        if self.audio is not None:
            self.audio.swap(self._program())
        if self._save_song_offset is not None:
            self._save_song_offset(self.song_offset_ms)
        self.notice = f"Music {self.song_offset_ms:+d} ms"

    def _music_at(self, speed: float):
        """The backing song stretched to `speed`, kept for next time. Slow: seconds."""
        if self.music is None or speed == 1.0:
            return self.music
        if speed not in self._stretched:
            self._stretched[speed] = stretch(self.music, speed)
            while len(self._stretched) > STRETCH_CACHE:
                del self._stretched[next(iter(self._stretched))]
        return self._stretched[speed]

    def _load_audio(self) -> None:
        assert self.audio is not None
        speed = self.practice.speed
        self.audio.load(self._program(), self.lead_in / speed, speed)

    def _program(self) -> np.ndarray:
        """Mix the click and the backing song into the engine's one buffer, at the
        current practice speed. With a backing song the click is only the
        count-in: over music it is noise."""
        speed, clicks = self.practice.speed, self._clicks
        if not self.config.metronome:
            clicks = []
        elif self.music is not None:
            clicks = [c for c in clicks if c[0] < 0]
        if speed < 1.0 and self.music is not None and speed not in self._stretched:
            print(f"preparing {speed * 100:.0f}% speed ...", flush=True)
        offset_s = (self.chart.audio.offset_ms if self.chart.audio else 0.0) / 1000
        # Everything in the program is in real seconds, which at `speed` are
        # 1/speed song seconds long.
        audio = self.audio
        assert audio is not None
        program = build_program(
            audio.sample_rate,
            self.lead_in / speed,
            [(t / speed, accent) for t, accent in clicks],
            self._music_at(speed),
            offset_s / speed,
            self.config.music_volume / 100,
            self.config.click_volume / 100,
        )
        return self._add_auto(program)

    def _add_auto(self, program: np.ndarray) -> np.ndarray:
        """Mix the auto-played drums into the program, where they are exact to
        the sample rather than to the frame that would have asked for them."""
        audio = self.audio
        assert audio is not None
        if not self.auto or self.config.hit_sounds == "off":
            return program
        speed, rate = self.practice.speed, audio.sample_rate
        sounds = []
        for note in self.notes:
            if note.lane not in self.auto:
                continue
            pcm = None
            if self.config.drum_kit == "song":
                pcm = self.kit.sound(note.lane, note.time)
            at = max(0, round((note.time + self.lead_in) / speed * rate))
            sounds.append((at, audio.sound(note.lane) if pcm is None else pcm))
        length = max([len(program), *(at + len(pcm) for at, pcm in sounds)])
        mix = np.zeros((length, 2), dtype=np.float32)
        mix[: len(program)] = program
        gain = np.float32(self.config.hit_volume / 100)
        for at, pcm in sounds:
            mix[at : at + len(pcm)] += pcm * gain
        return np.clip(np.round(mix), -32768, 32767).astype(np.int16)

    def _play_auto(self, now: float, wall: float) -> None:
        """Light the pads and clear the notes the game is playing."""
        while self._auto_next < len(self.notes) and self.notes[self._auto_next].time <= now:
            i = self._auto_next
            self._auto_next += 1
            lane = self.notes[i].lane
            if lane in self.auto:
                self.judge.results[i] = Judgement.PERFECT  # off the highway; not scored
                self.highway.register_auto(lane, wall)

    # -- practice: auto-play -------------------------------------------------

    def open_auto(self) -> None:
        """The card for choosing what the game plays; only from pause."""
        if self.paused and not self.finished and not self.watching and self._prep is None:
            self.picking = set(self.auto)
            self._picked_at.clear()

    def _toggle_auto(self, lane: str, wall: float) -> None:
        assert self.picking is not None
        if wall - self._picked_at.get(lane, -PICK_BOUNCE_S) >= PICK_BOUNCE_S:
            self.picking ^= {lane}
        self._picked_at[lane] = wall

    def close_auto(self, keep: bool) -> None:
        """Put the card away. A new choice starts the song (or loop) again."""
        choice, self.picking = self.picking, None
        if not keep or choice is None or choice == self.auto:
            return
        self._keep_run()
        self._kept = True  # before `auto` changes what its letters would say
        self.auto = choice
        self.used_practice = self.used_practice or bool(choice)
        if self.audio is not None:
            self._load_audio()
        self.start()

    def _auto_event(self, event: pygame.event.Event) -> bool:
        """While the card is up it takes the keys and clicks; drum keys pick."""
        if self.picking is None:
            return False
        if event.type == pygame.KEYDOWN:
            if event.key == pygame.K_ESCAPE:
                self.close_auto(keep=False)
            elif event.key == pygame.K_RETURN:
                self.close_auto(keep=True)
            else:
                self.keyboard.handle_event(event)
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            for rect, lane in self._pick_rows:
                if rect.collidepoint(event.pos):
                    self.picking ^= {lane}
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 3:
            self.close_auto(keep=False)
        elif event.type == pygame.KEYUP:
            self.keyboard.handle_event(event)
        else:
            return event.type != pygame.QUIT
        return True

    def _frame_at(self, song_time: float) -> int:
        """Where in the audio program a song time is."""
        assert self.audio is not None
        return round((song_time + self.lead_in) / self.practice.speed * self.audio.sample_rate)

    def _sync_audio(self) -> None:
        """Pull the clock onto the sound card's clock."""
        if self.audio is None:
            return
        observations = self.audio.drain_observations()
        if self._results_playing:
            return  # the results music says nothing about the song clock
        for song_time, perf_time in observations:
            self.clock.observe(song_time, perf_time)
            self.diagnostics.clock_error(self.clock.last_error_s)

    # -- running -------------------------------------------------------------

    def _keep_run(self, complete: bool = False) -> None:
        """Add this pass through the song to the history, once. One that was not
        `complete` was given up (reaching for Esc is not missing), so notes after the last hit
        are left out."""
        if self._kept or self.watching:
            return
        if self.past is None:
            if self._log_time is not None and self.recorded:
                self._log_time(seconds_of(self.recorded, self.practice.speed))
                self._kept = True
            return
        results, deltas = self.judge.results, self.judge.deltas
        played = [n.time for n, d in zip(self.judge.notes, deltas, strict=True) if d is not None]
        last = max([t for t, _ in self.recorded] + played, default=None)
        if last is None:
            return  # nobody played
        letters = []
        for note, result, delta in zip(self.judge.notes, results, deltas, strict=True):
            if (
                note.lane in self.judge.auto
                or result is None
                or (not complete and note.time > last)
            ):
                letters.append(history.UNPLAYED)
            elif result is Judgement.MISS or delta is None:  # no timing: waited for
                letters.append(history.MISSED)
            else:
                letters.append(history.PERFECT if result is Judgement.PERFECT else history.GOOD)
        self.past.add("".join(letters), self.recorded, self.practice.speed)
        self._kept = True

    def start(self) -> None:
        self.diagnostics.reset()  # a restart or a loop wrap is a fresh measurement
        while True:  # drop hits made before the song started
            try:
                self.hits.get_nowait()
            except queue.Empty:
                break
        # A loop starts straight at its first bar; otherwise the song starts
        # with its count-in.
        window = self.practice.window
        begin = window[0] if window else -self.lead_in
        self._keep_run()  # before it is forgotten
        self._kept = False
        self.judge.auto = frozenset(self.auto)
        self.judge.restart(window)
        self._auto_next = bisect_left([n.time for n in self.notes], begin)
        self.deltas.clear()
        self.recorded.clear()
        self._watch_i = 0
        self._offset_before, self._offset_note = None, ""
        self._keys_beside_kit = False
        self._nudged = False
        if self.replay is not None and not self.watching:
            self.ghost = Ghost(self.replay, self.notes, self.config.windows)
        self.used_practice = self.used_practice or self.watching  # no record for watching
        self.highway.hits.clear()
        self.highway.autos.clear()
        self.holding, self._hold_menu = None, False
        self._stop_count()
        self.finished = False
        self.failed = False
        if self.can_fail:  # made now: at the failure it would stall the picture
            if self._failed_scene is None:
                self._failed_scene = self._make_failed_scene()
            self._failed_scene.reset()
        self._finish_wall = None
        self._report = None
        self._results_still.clear()
        if self.audio is not None:
            voices.shared(voices.STAGE_CLEAR).start_loading(self.audio.sample_rate)
            voices.results_music().start_loading(self.audio.sample_rate)
            if self.can_fail:
                voices.shared(voices.STAGE_FAILED).start_loading(self.audio.sample_rate)
            if self._results_playing:  # a retry: the song goes back in the engine
                self.audio.stop()
                self._load_audio()
                self._results_playing = False
        # Anchor immediately after starting audio; the first audio callback
        # then pins the clock exactly (see _sync_audio).
        if self.audio is not None:
            self.audio.play(self._frame_at(begin))
        self.clock.start(begin)

    # -- practice: speed and loop --------------------------------------------

    @property
    def practising(self) -> bool:
        p = self.practice
        return bool(self.auto) or p.wait or p.speed < 1.0 or p.window is not None

    @property
    def paused(self) -> bool:
        """Paused by the player (or for a stretch), not just waiting for a note."""
        stopped = self.clock.paused and not self.failed
        return stopped and (self.holding is None or self._hold_menu)

    # -- practice: wait mode -------------------------------------------------

    def _check_wait(self, now: float) -> float:
        """Stop the song if the next note's time to be played has run out.
        Returns the (possibly earlier) song time."""
        if not self.practice.wait or self.holding is not None or self._prep is not None:
            return now
        if self.clock.paused or self.finished:
            return now
        i = self.judge.next_note()
        if i is None:
            return now
        due = self.judge.notes[i].time
        window = self.practice.window  # a loop must not wrap past an unplayed note
        if now <= due + self.config.windows.good_s and not (window and now >= window[1]):
            return now
        self.holding = due
        self._held = {
            k
            for k, n in enumerate(self.judge.notes)
            if abs(n.time - due) < CHORD_S and self.judge.results[k] is None
        }
        self.clock.hold(due)
        if self.audio is not None:
            self.audio.pause()
        return due

    def _held_hit(self, lane: str, wall: float) -> None:
        for i in sorted(self._held):
            if self.judge.notes[i].lane == lane:
                self._held.remove(i)
                self.judge.waited_hit(i)
                self.highway.register(lane, Judgement.GOOD, wall)
                break
        else:
            self.judge.stray(lane)
            self.highway.register(lane, Judgement.STRAY, wall)
        if not self._held:
            self._start_count(wall)

    def _beat_s(self) -> float:
        """One beat where it is stopped, in real seconds at the practice speed."""
        assert self.holding is not None
        bpm = self.tempo_bpms[max(bisect_right(self.tempo_times, self.holding) - 1, 0)]
        return 60.0 / bpm / self.clock.rate

    def _start_count(self, wall: float) -> None:
        """Count a bar in at the song's tempo before carrying on."""
        self._count_from = wall
        if self.audio is not None and self.config.metronome:
            beat = self._beat_s()
            clip = build_program(
                self.audio.sample_rate,
                0.0,
                [(i * beat, i == 0) for i in range(COUNT_BEATS)],
                click_gain=self.config.click_volume / 100,
            )
            self.audio.play_pcm(clip, channel=COUNT_CHANNEL)

    def _stop_count(self) -> None:
        if self._count_from is not None and self.audio is not None:
            self.audio.cut(COUNT_CHANNEL)
        self._count_from = None

    def _check_count(self, wall: float) -> None:
        """Carry on once the count is over."""
        if self._count_from is None or wall - self._count_from < COUNT_BEATS * self._beat_s():
            return
        self._count_from = None  # it has played out: nothing to cut
        self._go_on()

    def _go_on(self) -> None:
        """Carry the song on from the note it was waiting at."""
        assert self.holding is not None
        self._stop_count()
        begin = self.holding - self.clock.offset_s * self.clock.rate
        self.holding = None
        if self.audio is not None:
            self.audio.play(self._frame_at(begin))
        self.clock.start(begin)

    def _practice_key(self, key: int) -> bool:
        """[ and ] change the speed, 1 and 2 mark a loop, 3 clears it, W loops a weak spot."""
        if key not in PRACTICE_KEYS or self.watching or self.failed:
            return False
        if self._prep is not None:
            return True  # busy; the keys are ours, but ignored
        p = self.practice
        now = self.clock.now() if self.clock.running or self.clock.paused else 0.0
        if key in (pygame.K_1, pygame.K_2, pygame.K_3, pygame.K_w, pygame.K_t, pygame.K_a):
            self._leave_routine()
        if key == pygame.K_LEFTBRACKET:
            p.nudge_speed(-1, time.perf_counter())
        elif key == pygame.K_RIGHTBRACKET:
            p.nudge_speed(+1, time.perf_counter())
        elif key == pygame.K_1:
            p.mark_start(now)
        elif key == pygame.K_2:
            p.mark_end(now)
        elif key == pygame.K_h:
            p.wait = not p.wait
            self.notice = "Stops if you miss a note" if p.wait else ""
            if not p.wait and self.holding is not None and not self._hold_menu:
                self._go_on()
        elif key in (pygame.K_MINUS, pygame.K_EQUALS):
            step = NUDGE_BIG_MS if pygame.key.get_mods() & pygame.KMOD_SHIFT else NUDGE_MS
            self.nudge_music(step if key == pygame.K_EQUALS else -step)
        elif key == pygame.K_w:
            self._practise_weak_spot()
        elif key == pygame.K_a:
            self.open_auto()
        elif key == pygame.K_m:
            self.next_routine()
        elif key == pygame.K_t:
            p.trainer = None if p.trainer is not None else SpeedTrainer()
            self.notice = "" if p.trainer is None else "Speed trainer on: loop a section (1, 2)"
        else:
            p.clear_loop()
        return True

    # -- practice: the modes that move the loop ------------------------------

    def next_routine(self) -> None:
        """M: the next practice mode, and after the last one none. With a loop
        marked, the modes keep to it."""
        if not features.enabled("practice_modes"):
            return
        if self.routine is None:
            window = self.practice.window
            within = None
            if window is not None:
                bar = self.practice.bar_index
                within = (bar(window[0]), bar(window[1] - 1e-6))
            self._routines = routines(
                self.notes, self.bar_times, self.section_times, within
            )  # fmt: skip
            at = 0
        else:
            at = self._routines.index(self.routine) + 1
        paused = self.paused
        if at >= len(self._routines):
            self._leave_routine()
            self.practice.clear_loop()
            self.notice = "Practice mode off"
        else:
            if self.routine is None:
                self._own_auto = set(self.auto)
            self.practice.trainer = None
            self.routine = self._routines[at]
            self.notice = f"{self.routine.title}. M for the next mode"
        self._start_step()
        if paused:
            self.toggle_pause()  # still on the pause card, to choose and then go

    def _start_step(self) -> None:
        """Loop what the mode asks for now, played by whoever's turn it is."""
        if self.routine is not None:
            self.practice.set_loop_bars(*self.routine.span)
            auto = set(self.layout.lanes) if self.routine.watching else set(self._own_auto)
            self._set_auto(auto)
        self.start()

    def _leave_routine(self) -> None:
        if self.routine is None:
            return
        self.routine = None
        self._keep_run()
        self._kept = True  # before `auto` changes what its letters would say
        self._set_auto(set(self._own_auto))

    def _set_auto(self, lanes: set[str]) -> None:
        if lanes != self.auto:
            self.auto = lanes
            self.judge.auto = frozenset(lanes)
            if self.audio is not None:
                self._load_audio()

    def _spot_name(self, spot: tuple[int, int]) -> str:
        first, last = spot[0] + 1, spot[1] + 1
        return f"bar {first}" if first == last else f"bars {first}-{last}"

    @property
    def weak_spots(self) -> list[tuple[int, int]]:
        """The worst stretches (first bar, last bar, 0-based) of the last full run."""
        return list(self._weak)

    def set_weak_spots(self, spots: list[tuple[int, int]]) -> None:
        """Start with `spots` as the weak spots, looping the worst one."""
        self._weak = list(spots)
        self._weak_i = 0
        self._practise_weak_spot()

    def _practise_weak_spot(self) -> None:
        """Loop the worst stretch from the last results; again for the next worst."""
        if not self._weak:
            return
        first, last = self._weak[self._weak_i % len(self._weak)]
        self._weak_i += 1
        self.practice.set_loop_bars(first, last)
        self.start()

    def _change_speed(self, speed: float) -> None:
        """Switch to `speed`. The song is stretched in the background first if it
        has to be (seconds); the game waits, paused, until it is ready."""
        if self.music is not None and speed < 1.0 and speed not in self._stretched:
            if not self.clock.paused:
                self.clock.pause()
                if self.audio is not None:
                    self.audio.pause()

            def work() -> None:
                try:
                    self._music_at(speed)
                except Exception as exc:  # a failed stretch must not take the game down
                    self._prep_error = str(exc) or type(exc).__name__

            thread = threading.Thread(target=work, daemon=True)
            self._prep = (speed, thread)
            thread.start()
        else:
            self._switch_speed(speed)

    def _switch_speed(self, speed: float) -> None:
        self.practice.speed = speed
        self.clock.rate = speed
        if self.audio is not None:
            self._load_audio()
        self.start()

    def _check_practice(self, wall: float, now: float) -> float:
        """Finish a speed change, start one the player has settled on, wrap the
        loop. Returns the (possibly new) song time."""
        if self._prep is not None:
            speed, thread = self._prep
            if thread.is_alive():
                return now
            self._prep = None
            if self._prep_error is not None:
                print(f"could not stretch the song: {self._prep_error}", file=sys.stderr)
                self._prep_error = None
                self.start()
            else:
                self._switch_speed(speed)
            return self.clock.now()
        if self.paused or self.finished:
            return now
        due = self.practice.due_speed(wall)
        if due is not None:
            self._change_speed(due)
            return self.clock.now()
        if self.practice.wrap_due(now):
            self.practice.passes += 1
            self._keep_run(complete=True)
            if self.routine is not None:
                s = self.judge.stats
                self.routine.record(s.perfect + s.good >= s.total and s.stray == 0)
                self._start_step()
                return self.clock.now()
            faster = self._trainer_verdict()
            if faster is not None:
                self._change_speed(faster)  # starts the loop again once it is ready
            else:
                self.start()
            return self.clock.now()
        return now

    def _trainer_verdict(self) -> float | None:
        """Score the loop pass that just ended. Returns the faster speed to move to."""
        trainer = self.practice.trainer
        if trainer is None:
            return None
        s = self.judge.stats
        faster = trainer.record(s.total, s.perfect, s.good, s.stray, self.practice.speed)
        if faster is not None:
            self.notice = f"Clean! Up to {faster * 100:.0f}%"
        elif trainer.done:
            self.notice = "Full speed reached. Nice."
        return faster

    def _say_stage_clear(self) -> None:
        """The "stage clear" voice, at the volume of the music."""
        voice = voices.shared(voices.STAGE_CLEAR)
        if self.audio is not None and voice.pcm is not None and len(voice.pcm):
            # ducking: skipped to the score, the voice still sits above the music
            self.audio.play_pcm(voice.pcm, self.config.music_volume / 100, duck=True)

    def _check_failure(self, wall: float) -> None:
        """Stop the song if the gauge has emptied on an ordinary run."""
        if not self.can_fail or self.failed or self.finished:
            return
        if self.watching or self.practising or self.judge.gauge.value > 0:
            return
        self.failed, self._failed_wall = True, wall
        self.clock.pause()
        self._stop_count()
        if self.audio is not None:
            self.audio.stop()
            voice = voices.shared(voices.STAGE_FAILED)
            if voice.pcm is not None and len(voice.pcm):
                self.audio.play_pcm(voice.pcm, self.config.music_volume / 100)
        self._keep_run()

    def _results_audio(self, wall: float) -> None:
        """Start the results music when the score screen appears, and loop it."""
        if self.audio is None or not self.finished or self._clearing(wall):
            return
        if self._results_playing:
            if self.audio.at_end:
                self.audio.play()
            return
        track = voices.results_music()
        gain = self.config.music_volume / 100 * RESULTS_LEVEL
        if track.pcm is None or not len(track.pcm) or gain <= 0:
            return
        music = menu_music.fade_in(track.pcm, self.audio.sample_rate)
        program = build_program(self.audio.sample_rate, 0.0, music=music, music_gain=gain)
        self.audio.load(program, 0.0)
        self.audio.play()
        self._results_playing = True

    def _reveal_time(self, wall: float) -> float | None:
        """Seconds into the results reveal; None to show them finished at once."""
        if self.config.reduce_motion or self._finish_wall is None:
            return None
        return max(0.0, wall - self._finish_wall - CLEAR_S)

    def skip_reveal(self, wall: float) -> bool:
        """Jump to the finished score. False if nothing was still being revealed."""
        t = self._reveal_time(wall) if self.finished else None
        if t is None or t >= REVEAL_END or self._finish_wall is None:
            return False
        self._finish_wall = wall - CLEAR_S - REVEAL_END - 0.001
        return True

    def _clearing(self, wall: float) -> bool:
        """True while the STAGE CLEAR window is up (the score comes after it)."""
        return (
            self.finished and self._finish_wall is not None and wall - self._finish_wall < CLEAR_S
        )

    def skip_clear(self, wall: float) -> bool:
        """Go straight from the window to the score. False if it was not up."""
        if not self._clearing(wall):
            return False
        self._finish_wall = wall - CLEAR_S
        return True

    def toggle_pause(self) -> None:
        if self.finished or self.failed:
            return
        if self.holding is not None:  # the song is stopped already
            self._hold_menu = not self._hold_menu
            if self._hold_menu:
                self._stop_count()
            elif not self.practice.wait:
                self._go_on()  # wait mode was switched off from the menu
            elif not self._held:
                self._start_count(time.perf_counter())  # paused part way through it
            return
        if self.clock.paused:
            self.clock.resume()
            if self.audio is not None:
                self.audio.resume()
        else:
            self.clock.pause()
            if self.audio is not None:
                self.audio.pause()

    def run(self, max_seconds: float | None = None) -> Stats:
        """Run until the player quits. `max_seconds` caps wall time (for tests)."""
        frame_clock = pygame.time.Clock()
        started = time.perf_counter()
        self.start()
        if self.start_paused:
            self.toggle_pause()
        running = True
        while running:
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    running, self.closed = False, True
                elif (
                    self.system_event(event) or self._export_event(event) or self._auto_event(event)
                ):
                    pass
                elif (
                    (
                        event.type == pygame.KEYDOWN
                        and event.key in (pygame.K_ESCAPE, pygame.K_RETURN, pygame.K_SPACE)
                    )
                    or (event.type == pygame.MOUSEBUTTONDOWN and event.button in (1, 3))
                ) and self.skip_clear(time.perf_counter()):
                    pass  # the window gave way to the score; nothing else happens
                elif (
                    (
                        event.type == pygame.KEYDOWN
                        and event.key in (pygame.K_RETURN, pygame.K_SPACE)
                    )
                    or (event.type == pygame.MOUSEBUTTONDOWN and event.button == 1)
                ) and self.skip_reveal(time.perf_counter()):
                    pass  # the reveal jumped to its end
                elif (
                    event.type == pygame.KEYDOWN
                    and event.key == pygame.K_v
                    and self.can_export
                    and not self._clearing(time.perf_counter())
                ):
                    self.open_export()
                elif (
                    event.type == pygame.KEYDOWN
                    and event.key == pygame.K_o
                    and self.finished
                    and not self._clearing(time.perf_counter())
                ):
                    self.toggle_offset_fix()
                elif (
                    self.failed
                    and event.type == pygame.KEYDOWN
                    and event.key in (pygame.K_RETURN, pygame.K_BACKSPACE)
                ):
                    self.start()
                elif event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                    # Esc never throws a run away in one press: it pauses first.
                    if self.finished or self.failed or self.paused:
                        running = False
                    else:
                        self.toggle_pause()
                elif event.type == pygame.KEYDOWN and event.key == pygame.K_RETURN:
                    self.toggle_pause()
                elif event.type == pygame.KEYDOWN and event.key == pygame.K_BACKSPACE:
                    self.start()
                elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 3:
                    # right click: pause or resume; on the results screen, leave
                    if self.finished or self.failed:
                        running = False
                    elif self._prep is None:
                        self.toggle_pause()
                elif event.type == pygame.KEYDOWN and event.key == pygame.K_F3:
                    self.diagnostics.toggle()
                elif (
                    event.type == pygame.KEYDOWN
                    and event.key not in self.keyboard.keymap  # a drum key wins
                    and self._practice_key(event.key)
                ):
                    pass
                else:
                    self.keyboard.handle_event(event)

            wall = time.perf_counter()
            self.diagnostics.frame(wall)
            self._sync_audio()
            self._drain_hits(wall)
            self._check_count(wall)
            now = self._check_practice(wall, self._check_wait(self.clock.now()))
            self.used_practice = self.used_practice or self.practising
            self._play_replay(now, wall)
            self._play_auto(now, wall)
            if not (self.finished or self.failed) and self._prep is None:
                for res in self.judge.update(now):
                    self.highway.register(res.lane, res.judgement, wall)
                self._check_failure(wall)
                if now >= self.finish_time and not self.failed:
                    self.finished = True
                    self._finish_wall = wall
                    self._say_stage_clear()
                    self._keep_run(complete=True)

            self._results_audio(wall)
            if self.export_panel is not None:
                self.export_panel.step()
            self.draw(now, wall)
            self.present(idle_hide=True)
            frame_clock.tick(self.config.fps)
            if max_seconds is not None and wall - started >= max_seconds:
                running = False
        if self.export_panel is not None:
            self.export_panel.close()  # a half-made video is removed
        self._keep_run()
        if self.past is not None:
            self._weak = self.past.weak_spots(self.judge.notes, self.bar_times)
        self.close_video()
        if self.audio is not None:
            self.audio.stop()
        return self.judge.stats

    def _watch_pads(self, wall: float) -> None:
        """Note when the pause card or the results came up, for `_pad_menu`."""
        over = self.finished or self.failed
        state = "done" if over else "paused" if self.paused else ""
        if state != self._pad_state:
            wait = PADS_DONE_S if state == "done" else pads.GUARD_S
            self._pad_state, self._pads_from = state, wall + wait

    def _pad_menu(self, hit: HitEvent, wall: float) -> None:
        """Paused or finished, the snare is Enter and the left crash is Esc."""
        if not self._pad_state or wall < self._pads_from:
            return
        if hit.source != "midi" or hit.velocity < pads.MIN_VELOCITY:
            return
        key = {"snare": "Enter", "crash_l": "Esc"}.get(hit.lane)
        event = pointer.key_event(key) if key else None
        if event is not None:
            pygame.event.post(event)
            self._pads_from = wall + pads.GUARD_S

    def _drain_hits(self, wall: float) -> None:
        self._watch_pads(wall)
        while True:
            try:
                hit = self.hits.get_nowait()
            except queue.Empty:
                return
            if self.picking is None:
                self._pad_menu(hit, wall)
            if self.watching:
                continue  # the replay is playing; your hits are not part of it
            self.diagnostics.input_delay(wall - hit.time)
            if self.midi_connected and hit.source == "keyboard":
                self._keys_beside_kit = True
            self._hit_sound(hit)
            lane = self.layout.resolve(hit.lane)
            if lane is None:
                continue
            if self.picking is not None:
                self._toggle_auto(lane, wall)
                self.highway.register(lane, Judgement.STRAY, wall)
                continue
            if lane in self.auto:
                self.highway.register(lane, Judgement.STRAY, wall)  # the game's: no penalty
                continue
            if self.paused or self.finished or self.failed:
                self.highway.register(lane, Judgement.STRAY, wall)  # pads still light up
                continue
            if self._count_from is not None:
                self.highway.register(lane, Judgement.STRAY, wall)  # warming up: not judged
                continue
            if self.holding is not None:
                self._held_hit(lane, wall)
                continue
            t = self.clock.to_song_time(hit.time)
            self.recorded.append((t, lane))
            self._judge_hit(lane, t, wall)

    def _judge_hit(self, lane: str, t: float, wall: float) -> None:
        res = self.judge.hit(lane, t)
        self.highway.register(lane, res.judgement, wall, res.delta_s)
        if res.delta_s is not None:
            self.deltas.append(res.delta_s)

    def _play_replay(self, now: float, wall: float) -> None:
        """Make the stored hits that are due by `now`, with their drum sounds."""
        if not self.watching or self.paused or self.finished:
            return
        assert self.replay is not None
        hits = self.replay.hits
        while self._watch_i < len(hits) and hits[self._watch_i][0] <= now:
            t, lane = hits[self._watch_i]
            self._watch_i += 1
            self._hit_sound(HitEvent(lane=lane, velocity=100, time=wall, source="keyboard"))
            self._judge_hit(lane, t, wall)

    def _hit_sound(self, hit: HitEvent) -> None:
        """The drum sound for a hit, if the settings ask for one for this source."""
        mode = self.config.hit_sounds
        if self.audio is None or mode == "off" or (mode == "keyboard" and hit.source != "keyboard"):
            return
        gain = self.config.hit_volume / 100
        lane = self.layout.resolve(hit.lane)
        pcm = None
        if lane is not None and self.config.drum_kit == "song":
            at = self.holding if self.holding is not None else self.clock.to_song_time(hit.time)
            pcm = self.kit.sound(lane, at)
        if pcm is None:
            self.audio.play_sound(hit.lane, gain)
        else:  # a closing hi-hat cuts off the open one
            self.audio.play_pcm(pcm, gain, channel="hat" if lane in HAT_LANES else None)

    # -- drawing -------------------------------------------------------------

    def draw(self, now: float, wall: float) -> None:
        screen, hw = self.screen, self.highway
        if self.finished and self._prep is None and not self._clearing(wall):
            self._draw_results(self._reveal_time(wall))  # it covers the whole screen
            if self.export_panel is not None:
                self.export_panel.draw(screen, self.text)
            if self.diagnostics.visible:
                self._draw_diagnostics()
            return
        if self.failed and self._failed_scene and self._failed_scene.backdrop:
            self._draw_failed(now, wall)  # over the picture it kept
            return
        # What is on screen runs ahead of the judging by the visual offset, to
        # make up for a display that lags.
        # A stopped picture has no lag to make up: the awaited note sits on the line.
        lead = 0.0 if self.holding is not None else self.config.visual_offset_s
        seen = now + lead * self.clock.rate
        self._frame = self._video_frame(seen)
        behind = self._frame is not None and self.config.song_video == "background"
        if behind:
            screen.blit(self._frame, (0, 0))  # type: ignore[arg-type]
        else:
            self.backdrop.draw(screen, 0.0)  # still while playing: the notes are what moves
        hw.see_through = behind
        # The combo number would sit right under the pause and results overlays.
        over = self.finished or self.failed
        combo = 0 if over or self.paused else self.judge.stats.combo
        cue = None if over or self.paused else self.cue_at(seen)
        tempo = None if over or self.paused or cue else self.tempo_ahead(seen)
        announce = None
        if cue is not None:
            announce = partial(self._draw_cue, *cue, seen)
        elif tempo is not None:
            announce = partial(self._draw_tempo, *tempo)
        hw.draw(screen, seen, wall, self.judge.results, self.grid, combo, announce)
        if self.strip is not None:
            self.strip.draw(screen, seen)
        self._draw_gauge()
        self._draw_panel(now)
        self._draw_song_map(now)
        self._draw_side(now)
        if self._prep is not None:
            self._draw_preparing()
        elif self.finished and self._clearing(wall):
            draw_stage_clear(
                screen, self.text, self.chart.title, wall - (self._finish_wall or wall),
                self.config.reduce_motion,
            )  # fmt: skip
        elif self.failed:
            self._draw_failed(now, wall)
        elif self.picking is not None:
            self._draw_auto()
        elif self.paused:
            self._draw_paused()
        elif self.holding is not None:
            self._draw_waiting(wall)
        elif seen < 0 and cue is None:
            self._draw_count_in(seen)
        if self.diagnostics.visible:
            self._draw_diagnostics()

    def _make_failed_scene(self) -> FailedScene:
        return FailedScene(self.screen.get_size(), self.text, self.config.reduce_motion)

    def _draw_failed(self, now: float, wall: float) -> None:
        if self._failed_scene is None:  # the window changed size since the start
            self._failed_scene = self._make_failed_scene()
        self._failed_scene.draw(
            self.screen,
            wall - self._failed_wall,
            self.chart.title,
            now / max(self.finish_time, 1.0),
            self.judge.stats.max_combo,
            "Enter retry    Esc quit",
        )
        if self.diagnostics.visible:
            self._draw_diagnostics()

    def _video_frame(self, now: float) -> pygame.Surface | None:
        """The video's picture for this moment, at the size it is to be shown."""
        if self.video_path is None:
            return None
        if self.video_offset > 0.5 and now < self.video_offset:
            return None  # it comes in part way through the song
        if self.config.song_video == "window":
            size = (self.side.w, self.side.w * 9 // 16)
            brightness, fill = 1.0, False
        else:
            size = self.screen.get_size()
            brightness, fill = self.config.video_brightness / 100, True
        if self.video is None or self.video.size != size:
            self.close_video()
            self.video = VideoPlayer(self.video_path, size, brightness, fill)
        return self.video.frame_at(now - self.video_offset)

    def close_video(self) -> None:
        if self.video is not None:
            self.video.close()
            self.video = None

    def _draw_diagnostics(self) -> None:
        """The F3 overlay: small, top left, over everything else."""
        text, px = self.text, self.px
        lines = self.diagnostics.lines(self.audio)
        pad = px(14)
        w = max(text.width(line, ui.CAPTION) for line in lines) + 2 * pad
        line_h = text.font(ui.CAPTION).get_linesize() + px(2)
        card = pygame.Rect(px(8), px(8), w, line_h * len(lines) + 2 * pad)
        art.plate(self.screen, card, text.scale, alpha=0.94, cut=8)
        for i, line in enumerate(lines):
            text.draw(
                self.screen,
                line,
                ui.CAPTION,
                (card.left + pad, card.top + pad + i * line_h),
                ui.TEXT,
            )

    def _draw_gauge(self) -> None:
        """How it is going, along the foot of the lanes: yellow with running
        chevrons while healthy, red when low. Display only."""
        screen, px, r = self.screen, self.px, self.gauge_rect
        radius = px(8)
        pygame.draw.rect(
            screen, (24, 40, 226), r.inflate(px(6), px(6)), border_radius=radius + px(3)
        )
        pygame.draw.rect(screen, theme.CYAN, r, border_radius=radius)
        inner = r.inflate(-px(8), -px(8))
        pygame.draw.rect(screen, ui.WELL, inner, border_radius=px(4))
        value = self.judge.gauge.value
        fill = inner.inflate(-px(4), -px(4))
        full = fill.width
        fill.width = round(full * max(0.0, min(1.0, value)))
        if fill.width <= 0:
            return
        low = value < 0.3
        base, mark = ((236, 22, 76), (255, 110, 130)) if low else ((255, 200, 0), (255, 240, 120))
        pygame.draw.rect(screen, base, fill)
        prev = screen.get_clip()
        screen.set_clip(fill)
        step, h, lean = px(30), fill.height, px(10)
        for x in range(fill.left - step, fill.right + step, step):
            pygame.draw.polygon(screen, mark, [
                (x, fill.top), (x + px(9), fill.top), (x + px(9) + lean, fill.top + h // 2),
                (x + px(9), fill.bottom), (x, fill.bottom), (x + lean, fill.top + h // 2),
            ])  # fmt: skip
        screen.set_clip(prev)

    def _bar_number(self, t: float) -> int:
        return min(max(bisect_right(self.bar_times, t), 1), max(len(self.bar_times), 1))

    def _section(self, y: int, height: int, accent: ui.Color | None = None) -> pygame.Rect:
        """One panel of the score column, `height` tall from `y`. Returns its content area."""
        rect = pygame.Rect(self.panel.left, y, self.panel.width, height)
        inner = art.panel(
            self.screen, rect, self.text.scale, frame=HUD_FRAME, cut=14, accent=accent
        )
        return inner.inflate(-self.px(8), -self.px(8))

    def _panel_plan(self) -> list[tuple[int, Callable[[int, int, float, Stats], None]]]:
        """The score column's panels that fit, top to bottom, with their heights.
        On a short window the timing meter goes first, then the tally."""
        px = self.px
        warn = (self.config.metronome or self.has_music) and self.audio is None
        plan = [
            ("score", px(112), self._draw_score),
            ("tiles", px(158), self._draw_tiles),
            ("tally", px(166), self._draw_tally),
            ("timing", px(104), self._draw_timing),
            ("status", px(48 + (48 if warn else 0)), self._draw_status),
        ]
        min_gap = px(6)
        for optional in ("timing", "tally"):
            if sum(h for _, h, _ in plan) + (len(plan) - 1) * min_gap <= self.panel.height:
                break
            plan = [p for p in plan if p[0] != optional]
        return [(h, draw) for _, h, draw in plan]

    def _draw_panel(self, now: float) -> None:
        stats, px = self.judge.stats, self.px
        plan = self._panel_plan()
        spare = self.panel.height - sum(h for h, _ in plan)
        gap = max(px(2), min(px(24), spare // max(1, len(plan) - 1)))
        y = self.panel.top
        for height, draw in plan:
            draw(y, height, now, stats)
            y += height + gap

    def _draw_score(self, y: int, height: int, now: float, stats: Stats) -> None:
        """The score in a black box; the unused leading places stay dim."""
        px, inner = self.px, self._section(y, height, art.GOLD)
        chrome.label(self.screen, self.text, "SCORE", (inner.left, inner.top))
        well = pygame.Rect(
            inner.left, inner.top + px(30), inner.width, inner.bottom - inner.top - px(30)
        )
        art.well(self.screen, well, self.text.scale)
        score = str(stats.score).rjust(SCORE_DIGITS, "0")
        lead = len(score) - len(str(stats.score)) if stats.score else len(score) - 1
        ui.fancy(self.text, self.screen, score, 66, (well.centerx, well.centery), ui.CHROME_FILL,
                 anchor="center", tabular=True, faint=lead, outline=ui.WELL)  # fmt: skip
        ahead = self.ahead_of_best(now)
        if self.watching:
            words, color = "REPLAY", ui.ACCENT
        elif ahead is not None:
            words, color = f"BEST {ahead:+d}", ui.OK if ahead >= 0 else ui.WARN
        else:
            return
        self.text.draw(self.screen, words, ui.CAPTION, (inner.right, inner.top), color,
                       "topright", display=True)  # fmt: skip

    def ahead_of_best(self, now: float) -> int | None:
        """Points ahead of (or behind) the best run at the same moment, if racing it."""
        if self.ghost is None or self.used_practice:
            return None
        return self.judge.stats.score - self.ghost.score_at(now)

    def _draw_tiles(self, y: int, height: int, now: float, stats: Stats) -> None:
        """Accuracy, then the best combo so far, each a big number in a black box."""
        px, inner = self.px, self._section(y, height)
        judged = stats.perfect + stats.good + stats.miss
        accuracy = f"{stats.accuracy * 100:.1f}%" if judged else "--"
        rows = (
            ("ACCURACY", accuracy, ui.GOLD_FILL),
            ("MAX COMBO", str(stats.max_combo), ui.CHROME_FILL),
        )
        row_h = inner.height // 2
        for i, (name, value, fill) in enumerate(rows):
            top = inner.top + i * row_h
            chrome.label(
                self.screen, self.text, name, (inner.left, top + row_h // 2), anchor="midleft"
            )
            well = pygame.Rect(inner.right - px(124), top + px(5), px(124), row_h - px(10))
            art.well(self.screen, well, self.text.scale)
            ui.fancy(self.text, self.screen, value, ui.VALUE, (well.right - px(10), well.centery),
                     fill, "midright", outline=ui.WELL, tabular=True)  # fmt: skip

    def _draw_tally(self, y: int, height: int, now: float, stats: Stats) -> None:
        """Judgement counts, a row each."""
        screen, text, px = self.screen, self.text, self.px
        inner = self._section(y, height)
        rows = (
            ("PERFECT", stats.perfect, Judgement.PERFECT), ("GOOD", stats.good, Judgement.GOOD),
            ("MISS", stats.miss, Judgement.MISS), ("STRAY", stats.stray, Judgement.STRAY),
        )  # fmt: skip
        row_h = inner.height // len(rows)
        for i, (name, count, judgement) in enumerate(rows):
            cy = inner.top + i * row_h + row_h // 2
            color = ui.JUDGE_COLORS[judgement]
            if i:
                pygame.draw.line(screen, (84, 74, 236), (inner.left, cy - row_h // 2),
                                 (inner.right, cy - row_h // 2), max(1, px(1)))  # fmt: skip
            text.draw(screen, name, ui.BODY, (inner.left, cy), color, "midleft", display=True)
            text.draw(screen, str(count), ui.BODY + 4, (inner.right, cy), ui.TEXT, "midright",
                      display=True)  # fmt: skip

    def _draw_timing(self, y: int, height: int, now: float, stats: Stats) -> None:
        inner = self._section(y, height)
        ui.timing_meter(
            self.screen, self.text, inner, tuple(self.deltas), self.config.windows.perfect_s,
            self.config.windows.good_s, TIMING_HISTORY, empty_caption="Timing shows here",
        )  # fmt: skip

    def _draw_status(self, y: int, height: int, now: float, stats: Stats) -> None:
        """Whether the drums are connected, and a warning when there is no sound."""
        screen, text, px = self.screen, self.text, self.px
        inner = self._section(y, height)
        cy = inner.top + px(13)
        chrome.led(screen, text, (inner.left + px(8), cy), self.midi_connected)
        status = text.fit(self.midi_status, ui.CAPTION, inner.width - px(26))
        text.draw(screen, status, ui.CAPTION, (inner.left + px(24), cy), ui.TEXT, "midleft")
        if (self.config.metronome or self.has_music) and self.audio is None:
            for line in chrome.wrap("No audio device, so no click or music", text.font(ui.CAPTION),
                                    inner.width)[:2]:  # fmt: skip
                cy += px(24)
                text.draw(screen, line, ui.CAPTION, (inner.left, cy), ui.WARN, "midleft")

    # the song: its map beside the lanes, what it is on the right

    def _draw_song_map(self, now: float) -> None:
        screen, text, px = self.screen, self.text, self.px
        art.panel(screen, self.map_rect, text.scale, cut=8)
        track = self._map_track()
        art.well(screen, track.inflate(px(4), px(4)), text.scale)
        cx = self.map_rect.centerx
        text.draw(
            screen, "END", ui.CAPTION, (cx, self.map_rect.top + px(18)), ui.TEXT_DIM, "center"
        )
        text.draw(screen, "START", ui.CAPTION, (cx, self.map_rect.bottom - px(17)), ui.TEXT_DIM,
                  "center")  # fmt: skip
        t = max(now, 0.0)
        progress = min(t / self.last_note_time, 1.0) if self.last_note_time > 0 else 1.0
        head = round((1 - progress) * track.h)  # rows from here down have been played
        screen.blit(self._map_ahead, track)
        screen.blit(self._map_played, (track.left, track.top + head),
                    pygame.Rect(0, head, track.w, track.h - head))  # fmt: skip
        y, a = track.top + head, px(8)
        pygame.draw.rect(screen, ui.TEXT, pygame.Rect(track.left, y - px(1), track.w, px(3)))
        left = self.map_rect.left
        pygame.draw.polygon(screen, theme.YELLOW, [(left - px(4), y - a), (left + px(8), y),
                                                   (left - px(4), y + a)])  # fmt: skip

    def _draw_side(self, now: float) -> None:
        """The song on a white card, practice notes, the mascot and the keys."""
        px, r = self.px, self.side
        y = self._draw_song(r.top, now) + px(12)
        if self._frame is not None and self.config.song_video == "window":
            box = self._frame.get_rect(topleft=(r.left, y))
            pygame.draw.rect(self.screen, art.GOLD, box.inflate(px(8), px(8)))
            self.screen.blit(self._frame, box)
            y = box.bottom + px(16)
        practice = self.practice.describe()
        if self.auto:
            count = len(self.auto)
            played = f"auto-play: {count} drum{'s' if count > 1 else ''}"
            practice = f"{played}, {practice}" if practice else played
        if self.routine is not None:
            practice = f"{self.routine.describe()}    {practice}"
        if self.song_offset_ms:
            moved = f"Music {self.song_offset_ms:+d} ms"
            practice = f"{practice}, {moved}" if practice else moved
        if practice:
            box = pygame.Rect(r.left, y, r.w, px(72 if self.notice else 44))
            inner = art.panel(self.screen, box, self.text.scale, HUD_FRAME, accent=art.GREEN)
            self.text.draw(self.screen, self.text.fit(practice, ui.CAPTION, inner.w), ui.CAPTION,
                           (inner.left, inner.top + px(4)), ui.TEXT)  # fmt: skip
            if self.notice:
                self.text.draw(self.screen, self.text.fit(self.notice, ui.CAPTION, inner.w),
                               ui.CAPTION, (inner.left, inner.top + px(30)), ui.OK)  # fmt: skip
            y = box.bottom + px(12)
        foot = self._draw_keys()
        room = foot - px(12) - y
        poster = art.mascot_poster(r.w, min(room, r.w), round(self.text.scale, 3))
        # the failed scene has its own, larger, mascot
        if poster is not None and room > px(160) and not self.failed:
            self.screen.blit(poster, (r.left, y + room - poster.get_height()))

    def _draw_keys(self) -> int:
        """The controls that apply right now, at the foot of the column, unless
        F1 has them hidden. Returns their top."""
        text, px, r = self.text, self.px, self.side
        if not chrome.hints_visible():
            return r.bottom + px(12)
        if self.finished:
            hints = "Backspace retry    Esc quit"
        elif self.paused:
            hints = "Enter resume    Backspace restart    Esc quit"
        else:
            hints = "Esc pause    Backspace restart    F11 fullscreen"
        lines = len(chrome.hint_lines(text, hints, r.w - px(24)))
        box = pygame.Rect(r.left, r.bottom - lines * px(32) - px(14), r.w, lines * px(32) + px(14))
        art.plate(self.screen, box, text.scale)
        chrome.key_hints_block(self.screen, text, hints, (box.left + px(12), box.top + px(23)),
                               box.w - px(24), px(32))  # fmt: skip
        return box.top

    def _draw_song(self, y: int, now: float) -> int:
        """What is playing: jacket, title, artist, then the bar, the section and
        the tempo. Returns the card's bottom."""
        screen, text, px = self.screen, self.text, self.px
        card = pygame.Rect(self.side.left, y, self.side.w, px(BANNER_SIDE + 20))
        art.card(screen, card, text.scale)
        slot = pygame.Rect(card.left + px(10), card.top + px(10), px(BANNER_SIDE), px(BANNER_SIDE))
        if self._banner is not None:
            screen.blit(self._banner, self._banner.get_rect(center=slot.center))
        else:  # no jacket: a tile with the title's first letter
            pygame.draw.rect(screen, art.ORANGE, slot)
            pygame.draw.rect(screen, theme.COBALT, (slot.left, slot.centery, slot.w, slot.h // 2))
            initial = (self.chart.title.strip()[:1] or "?").upper()
            ui.fancy(text, screen, initial, 110, slot.center, ui.CHROME_FILL, "center")
        x = slot.right + px(12)
        room = card.right - px(12) - x
        size = ui.BODY + 2
        lines = chrome.wrap(self.chart.title, text.font_for(self.chart.title, size, True), room)
        if len(lines) > 2:
            lines = [lines[0], " ".join(lines[1:])]
        ty = card.top + px(24)
        for line in lines:
            text.draw(screen, text.fit(line, size, room, True), size, (x, ty), ui.INK, "midleft",
                      display=True)  # fmt: skip
            ty += px(26)
        if self.chart.artist:
            text.draw(screen, text.fit(self.chart.artist, ui.CAPTION, room), ui.CAPTION, (x, ty),
                      ui.INK_DIM, "midleft")  # fmt: skip
        strip = pygame.Rect(card.left, card.bottom + px(6), card.w, px(34))
        art.plate(screen, strip, text.scale)
        t = max(now, 0.0)
        bpm = self.tempo_bpms[max(bisect_right(self.tempo_times, t) - 1, 0)]
        ry = strip.top + px(6)
        w = text.tabular(
            screen, f"Bar {self._bar_number(t)}", ui.CAPTION, (strip.left + px(12), ry)
        )
        tempo = f"{bpm:.0f} BPM"
        bw = text.tabular(screen, tempo, ui.CAPTION, (strip.right - px(12), ry), ui.LABEL,
                          "right")  # fmt: skip
        si = bisect_right(self.section_times, t) - 1
        if si >= 0:
            space = strip.w - w - bw - px(48)
            if space > px(30):
                name = text.fit(self.chart.sections[si].name, ui.CAPTION, space)
                text.draw(screen, name, ui.CAPTION, (strip.left + px(24) + w, ry), ui.ACCENT)
        return strip.bottom

    def _highway_point(self, fraction: float) -> tuple[int, int]:
        hw = self.highway
        return hw.rect.centerx, round(hw.rect.top + (hw.hit_y - hw.rect.top) * fraction)

    def _draw_count_in(self, now: float) -> None:
        """Count the clicks as they sound: 1, 2, 3, 4."""
        self._draw_count(sum(1 for t in self.count_in if t <= now + 0.02))

    def _draw_count(self, counted: int) -> None:
        center = self._highway_point(0.42)
        words = str(counted) if counted else "READY"
        band = pygame.Rect(0, 0, self.highway.rect.width - self.px(16), self.px(150))
        band.center = center
        art.button(
            self.screen, band, art.ORANGE if counted else art.BLUE, self.text.scale, True, 40
        )
        size = ui.DISPLAY + 40 if counted else 110
        ui.fancy(self.text, self.screen, words, size, center, ui.CHROME_FILL, "center")

    def cue_at(self, now: float) -> tuple[float, Cue] | None:
        """The drill to announce at song time `now`, and when it starts; None
        while one is being played."""
        for start, at, cue in self.cues:
            if now < at:
                return (at, cue) if now >= start - 0.02 else None
        return None

    def _draw_cue(self, at: float, cue: Cue, now: float) -> None:
        """What is next, on the lanes in the rest before it: its name, its sticking
        and the beats left. The notes on their way pass over it."""
        screen, text, px, hw = self.screen, self.text, self.px, self.highway
        card = pygame.Rect(0, 0, hw.road.width - px(16), px(292))
        card.midtop = (hw.road.centerx, hw.rect.top + px(56))
        art.plate(screen, card, text.scale, edge=art.GOLD, lit=0.6)
        room = card.width - px(32)
        what = "First up" if cue.number == 1 and cue.count > 1 else "Next up"
        if cue.count > 1:
            what += f"  {cue.number} of {cue.count}"
        chrome.label(screen, text, what if cue.count > 1 else "Get ready",
                     (card.centerx, card.top + px(24)), anchor="center")  # fmt: skip
        size = ui.VALUE + 8
        while size > ui.BODY and text.width(cue.name.upper(), size, True) > room:
            size -= 2
        ui.fancy(text, screen, text.fit(cue.name.upper(), size, room, True), size,
                 (card.centerx, card.top + px(66)), ui.CHROME_FILL, "center")  # fmt: skip
        y = card.top + px(122)
        # This row fades as the first notes come down to it: theirs are the letters to
        # read by then, and the strip has them too.
        near = (at - now) - (hw.hit_y - y + px(30)) / hw.pps
        alpha = round(255 * max(0.0, min(1.0, near / CUE_FADE_S)))
        if not alpha:
            pass
        elif cue.sticking:
            step = min(px(44), room // len(cue.sticking))
            x = card.centerx - step * (len(cue.sticking) - 1) // 2
            for i, letter in enumerate(cue.sticking):
                d = round(step * (0.9 if letter.isupper() else 0.66))
                self._cue_badges.draw(screen, letter.upper(), d, (x + i * step, y), alpha)
        else:
            text.draw(screen, text.fit(cue.hint, ui.BODY, room), ui.BODY, (card.centerx, y),
                      ui.TEXT, "center", alpha)  # fmt: skip
        beat = 60 / self.tempo_bpms[max(bisect_right(self.tempo_times, at) - 1, 0)]
        left = max(1, ceil((at - now) / beat - 0.02 / beat))  # drops with each click
        ui.fancy(text, screen, str(left), ui.DISPLAY, (card.centerx, card.bottom - px(74)),
                 ui.GOLD_FILL, "center")  # fmt: skip

    def tempo_ahead(self, now: float) -> tuple[int, float, float] | None:
        """The tempo change to warn of at song time `now`, as (beats left, old
        BPM, new BPM): shown for the last bar before it."""
        for at, old, new in self.tempo_changes:
            if now < at:
                beats = ceil((at - now) * old / 60)
                return (beats, old, new) if now >= 0 and beats <= COUNT_BEATS else None
        return None

    def _draw_tempo(self, beats: int, old: float, new: float) -> None:
        """A card at the top of the lanes; the notes on their way pass over it."""
        screen, text, px, hw = self.screen, self.text, self.px, self.highway
        card = pygame.Rect(0, 0, hw.road.width - px(16), px(132))
        card.midtop = (hw.road.centerx, hw.rect.top + px(56))
        color = art.ORANGE if new > old else art.BLUE
        art.plate(screen, card, text.scale, edge=color, lit=0.6)
        word = "Faster" if new > old else "Slower"
        chrome.label(screen, text, f"{word} in {beats}", (card.centerx, card.top + px(28)),
                     anchor="center")  # fmt: skip
        text.draw(screen, f"{new:.0f} BPM", ui.SCORE, (card.centerx, card.top + px(82)),
                  art.GOLD, "center", display=True)  # fmt: skip

    def _draw_waiting(self, wall: float) -> None:
        """Stopped for a note: say so plainly, then count back in."""
        dim = pygame.Surface(self.highway.rect.size, pygame.SRCALPHA)
        dim.fill((0, 0, 24, 110))
        # Down to the hit line only: the awaited note and the pads stay bright.
        above = pygame.Rect(0, 0, dim.get_width(), self.highway.hit_y - self.px(30))
        self.screen.blit(dim, self.highway.rect.topleft, above)
        if self._count_from is not None:
            beats = int((wall - self._count_from) / self._beat_s()) + 1
            self._draw_count(max(1, min(beats, COUNT_BEATS)))
            return
        px = self.px
        band = pygame.Rect(0, 0, self.highway.rect.width - px(16), px(150))
        band.center = self._highway_point(0.42)
        art.button(self.screen, band, art.BLUE, self.text.scale, True, 40)
        ui.fancy(self.text, self.screen, "WAITING", ui.SCORE, (band.centerx, band.top + px(58)),
                 ui.CHROME_FILL, "center")  # fmt: skip
        words = self.text.fit("Hit the note on the line", ui.BODY, band.width - px(24))
        self.text.draw(self.screen, words, ui.BODY, (band.centerx, band.bottom - px(34)),
                       ui.TEXT, "center")  # fmt: skip

    def _overlay_w(self) -> int:
        return min(self.px(720), self.screen.get_width() - self.px(60))

    def _overlay_card(self, height: int, middle: bool = False) -> pygame.Rect:
        """Dim everything and put a panel over the lanes. Returns its content area."""
        self.screen.blit(self._shade, (0, 0))
        cx, cy = self._highway_point(0.42)
        card = pygame.Rect(0, 0, self._overlay_w(), height)
        card.center = (cx, self.screen.get_height() // 2 if middle else cy)  # a tall one
        card.clamp_ip(self.screen.get_rect())
        return art.panel(self.screen, card, self.text.scale, accent=art.GOLD)

    def _draw_preparing(self) -> None:
        px = self.px
        inner = self._overlay_card(px(170))
        speed = self._prep[0] if self._prep else self.practice.speed
        words = self.text.fit(
            f"PREPARING {speed * 100:.0f}% SPEED", ui.VALUE, inner.width - px(20), True
        )
        ui.fancy(
            self.text,
            self.screen,
            words,
            ui.VALUE,
            (inner.centerx, inner.top + px(46)),
            anchor="center",
        )
        dots = "." * (int(time.perf_counter() * 3) % 4)
        self.text.draw(self.screen, f"Stretching the song{dots}", ui.BODY,
                       (inner.centerx - px(90), inner.top + px(92)), ui.TEXT_DIM)  # fmt: skip

    def _draw_auto(self) -> None:
        """Which drums the game plays: a row each, toggled by hitting the pad."""
        px, text = self.px, self.text
        assert self.picking is not None
        lanes = self.layout.lanes
        row = min(px(34), (self.screen.get_height() - px(240)) // len(lanes))
        inner = self._overlay_card(px(190) + len(lanes) * row, middle=True)
        ui.fancy(text, self.screen, "AUTO-PLAY", ui.SCORE,
                 (inner.centerx, inner.top + px(44)), anchor="center")  # fmt: skip
        text.draw(self.screen, "Hit a pad to hand it to the game", ui.CAPTION,
                  (inner.centerx, inner.top + px(90)), ui.TEXT_DIM, "center")  # fmt: skip
        self._pick_rows = []
        y = inner.top + px(108)
        for lane in lanes:
            rect = pygame.Rect(inner.left + px(60), y, inner.w - px(120), row - px(2))
            on = lane in self.picking
            if on:
                pygame.draw.rect(self.screen, ui.WELL, rect, border_radius=px(6))
            color = ui.LANE_COLORS[lane] if on else ui.TEXT_DIM
            text.draw(self.screen, LANE_NAMES[lane], ui.BODY, (rect.left + px(16), rect.centery),
                      color, "midleft")  # fmt: skip
            text.draw(self.screen, "AUTO" if on else "you", ui.BODY,
                      (rect.right - px(16), rect.centery), color, "midright")  # fmt: skip
            self._pick_rows.append((rect, lane))
            y += row
        chrome.key_hints_block(self.screen, text, "Enter done    Esc cancel",
                               (inner.centerx, y + px(24)), inner.w, px(30), "center",
                               ui.TEXT, always=True)  # fmt: skip

    def _draw_paused(self) -> None:
        px, text = self.px, self.text
        lines = (
            "Enter resume    Backspace restart    Esc quit",
            "[ ] speed    1 2 loop start and end    3 clear loop    T speed trainer    H wait mode"
            "    A auto-play    - = music timing"
            + ("    M practice modes" if features.enabled("practice_modes") else "")
            + ("    W weak spot" if self._weak else ""),
        )
        width = self._overlay_w() - px(60)
        count = sum(len(chrome.hint_lines(text, line, width)) for line in lines)
        inner = self._overlay_card(px(150) + count * px(36))
        ui.fancy(
            text,
            self.screen,
            "PAUSED",
            ui.SCORE,
            (inner.centerx, inner.top + px(60)),
            anchor="center",
        )
        y = inner.top + px(128)
        for line in lines:
            n = chrome.key_hints_block(self.screen, text, line, (inner.centerx, y), width, px(36),
                                       "center", ui.TEXT, always=True)  # fmt: skip
            y += n * px(36)

    @property
    def can_export(self) -> bool:
        """A finished run can be made into a video if it went straight through at
        full speed, or is the best run being watched."""
        return self.finished and (self.watching or not self.used_practice)

    def open_export(self) -> None:
        if not self.can_export:
            return
        hits = self.replay.hits if self.watching and self.replay else tuple(self.recorded)
        run = Run(
            self.chart, self.notes, self.grid, self.layout, hits, self.lead_in,
            self.finish_time, [(t, a) for t, a in self._clicks if t < 0], self.music,
            self._kit_sounds,
        )  # fmt: skip
        self.export_panel = ExportPanel(run, self.config)

    def _export_event(self, event: pygame.event.Event) -> bool:
        """While the Make video card is up it takes the keys and the mouse."""
        panel = self.export_panel
        if panel is None:
            return False
        if event.type == pygame.KEYDOWN:
            panel.key(event.key)
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            panel.click(event.pos)
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 3:
            panel.key(pygame.K_ESCAPE)
        if panel.closed:
            self.export_panel = None
        return True

    # -- results: the timing offset -------------------------------------------

    @property
    def offset_shift(self) -> int | None:
        """The change to `audio.offset_ms` this run argues for, or None."""
        straight = self.finished and not (self.used_practice or self.watching)
        if not straight or self._nudged or self._keys_beside_kit or self._offset_before is not None:
            return None
        return suggest_shift([d for d in self.judge.deltas if d is not None])

    def toggle_offset_fix(self) -> None:
        """Save the suggested offset, or put back the one it replaced."""
        if self._offset_before is not None:
            offset_ms = round(self._offset_before * 1000)
        else:
            shift = self.offset_shift
            if shift is None:
                return
            lo, hi = OFFSET_RANGE
            offset_ms = max(lo, min(hi, round(self.config.audio_offset_s * 1000) + shift))
        try:
            saved.save_section("audio", {"offset_ms": offset_ms})
        except OSError as exc:
            print(f"could not save the offset: {exc}", file=sys.stderr)
            self._offset_note = "Could not save the timing offset"
        else:
            undoing = self._offset_before is not None
            self._offset_before = None if undoing else self.config.audio_offset_s
            self._offset_note = f"Timing offset is now {offset_ms:+d} ms"
            self.config = replace(self.config, audio_offset_s=offset_ms / 1000)
            self.clock.offset_s = self.config.audio_offset_s  # a retry uses it at once
            self.offset_saved = True
        self._results_still.clear()

    def _results_hints(self) -> str:
        hints = "Backspace retry    Esc quit"
        if self.can_export:
            hints = "V make video    " + hints
        if self._offset_before is not None:
            hints = "O undo timing fix    " + hints
        elif (shift := self.offset_shift) is not None:
            side = "late" if shift < 0 else "early"
            hints = f"O fix {abs(shift)} ms {side} timing    " + hints
        if self._weak:
            hints = f"W practise {self._spot_name(self._weak[0])}    " + hints
        return hints

    def _draw_results(self, t: float | None) -> None:
        if self._report is None:
            self._report = build_report(self.judge, self.bar_times)
            self._weak = (
                self._report.weak_spots()
                if self.past is None
                else self.past.weak_spots(self.judge.notes, self.bar_times)
            )
            self._weak_i = 0
        letter = grade(self.judge.stats.accuracy)
        draw_results(
            self.screen, self.text, self._report, self.judge.stats, letter,
            GRADE_COLORS[letter], self.config.windows, self._results_hints(),
            self.chart.title, self.backdrop, t, self._results_still,
        )  # fmt: skip
        if self._offset_note and (t is None or t >= REVEAL_END):
            y = self.screen.get_height() - self.px(STATUS_H) // 2
            self.text.draw(self.screen, self._offset_note, ui.BODY, (self.px(24), y), ui.OK,
                           "midleft")  # fmt: skip
