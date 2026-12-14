"""The play screen: runs one chart from count-in to results.

Distances in the drawing code are design pixels (the design is 1280 x 720)
and go through `self.px`, so the whole screen scales with the window.
"""

from __future__ import annotations

import queue
import sys
import threading
import time
from bisect import bisect_right
from collections import deque
from collections.abc import Callable

import pygame

from drumgame.chart.model import Chart
from drumgame.chart.simplify import collapse_lanes
from drumgame.chart.timing import beat_grid, chart_tempo_map, resolve_notes
from drumgame.config import Config
from drumgame.game import art, chrome, theme, ui, voices
from drumgame.game.audio import AudioEngine, build_program
from drumgame.game.clock import SongClock
from drumgame.game.diagnostics import Diagnostics
from drumgame.game.highway import Highway
from drumgame.game.judge import Judge, Judgement, Stats, grade
from drumgame.game.metronome import click_schedule
from drumgame.game.practice import Practice, SpeedTrainer
from drumgame.game.report import Report, build_report
from drumgame.game.results_view import draw_results, draw_stage_clear
from drumgame.game.screens.base import Screen
from drumgame.game.stretch import stretch
from drumgame.input.events import HitEvent
from drumgame.input.keyboard_in import KeyboardInput

END_PAD_S = 1.5  # after the last note: the stage clear window opens then
CLEAR_S = 3.0  # how long the STAGE CLEAR window stays before the score
MARGIN = 16
GAP = 12  # between the gauge, the highway and the panels
GAUGE_PANEL_W = 74
GAUGE_CELLS = 24
PANEL_MIN_W = 400
PANEL_MAX_W = 470
MAX_LANE_W = 100
TIMING_HISTORY = 24
MAP_H = 40  # song map height
BANNER_SIDE = 64  # the banner fits a square this big, beside the title
STAGE_DIM = 0.45  # how much the stage behind the play screen is darkened
HUD_FRAME = 8  # the side panels' steel frames are thinner than the menus'
SCORE_DIGITS = 7
STRETCH_CACHE = 3  # stretched copies of the song kept, most recent first out
MAP_BIN = 6  # width of one song-map column, including its 2 px gap
PRACTICE_KEYS = frozenset(
    (
        pygame.K_LEFTBRACKET,
        pygame.K_RIGHTBRACKET,
        pygame.K_1,
        pygame.K_2,
        pygame.K_3,
        pygame.K_w,
        pygame.K_t,
    )
)
GRADE_COLORS = {"S": ui.JUDGE_COLORS[Judgement.PERFECT], "A": ui.OK, "B": ui.ACCENT,
                "C": ui.WARN, "D": ui.JUDGE_COLORS[Judgement.MISS]}  # fmt: skip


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
    ) -> None:
        """`audio` plays the click and `music` (decoded PCM, see
        `audio.load_music`); without it the game runs silent on the CPU clock.
        `speed` (0.5 to 1) starts in practice mode at that fraction of full speed.
        `start_paused` opens on the pause screen, which lists the practice keys.
        `trainer` arms the speed trainer (T switches it on and off)."""
        self.start_paused = start_paused
        self.chart = chart
        self.config = config  # arrange() needs it before Screen.__init__ runs
        self.hits = hits
        self.keyboard = keyboard
        self.midi_status = midi_status
        self.midi_connected = midi_connected
        self.layout = config.layout

        tempo_map = chart_tempo_map(chart)
        self.notes = resolve_notes(collapse_lanes(chart.notes, self.layout), tempo_map)
        self.last_note_time = self.notes[-1].time if self.notes else 0.0
        self.end_time = self.last_note_time + END_PAD_S
        beats = beat_grid(chart.resolution, chart.time_signatures, chart.end_tick)
        self.grid = [(tempo_map.tick_to_seconds(b.tick), b.beat == 0) for b in beats]
        self.bar_times = [t for t, is_bar in self.grid if is_bar]
        self.tempo_times = [tempo_map.tick_to_seconds(t.tick) for t in chart.tempos]
        self.tempo_bpms = [t.bpm for t in chart.tempos]
        self.section_times = [tempo_map.tick_to_seconds(s.tick) for s in chart.sections]
        self.lead_in, clicks = click_schedule(chart, tempo_map)
        self.count_in = [t for t, _ in clicks if t < 0]
        self.banner_src = self._load_banner(banner_path)
        self.audio = audio
        self.music = music
        self.has_music = music is not None
        self._clicks = clicks
        self.practice = Practice(self.bar_times, self.end_time, speed)
        self.notice = ""  # a line shown under the practice status, e.g. after a speed-up
        if trainer:
            self.practice.trainer = SpeedTrainer()
        self._stretched: dict[float, object] = {}
        self._prep: tuple[float, threading.Thread] | None = None  # a speed being prepared
        self._prep_error: str | None = None
        self.used_practice = (
            False  # set once speed or a loop was in play; such a run sets no record
        )
        if audio is not None:
            self._load_audio()

        self.key_labels: dict[str, str] = {}
        for key_name, lane in config.keyboard.items():
            shown = self.layout.resolve(lane)
            if shown is not None:
                self.key_labels.setdefault(shown, key_name.upper())

        self.clock = SongClock(config.audio_offset_s, rate=self.practice.speed)
        self.judge = Judge(self.notes, config.windows)
        self.deltas: deque[float] = deque(maxlen=TIMING_HISTORY)
        self.diagnostics = Diagnostics()
        self.diagnostics.visible = config.diagnostics
        self._report: Report | None = None
        self._weak: list[tuple[int, int]] = []  # bars to practise, from the last report
        self._weak_i = 0
        self.finished = False
        self._finish_wall: float | None = (
            None  # when the song ended: the clear window runs from here
        )
        super().__init__(screen, config)

    # -- layout --------------------------------------------------------------

    def arrange(self) -> None:
        """Lay everything out for the current surface."""
        w, h = self.screen.get_size()
        px = self.px

        # Left to right: gauge panel, highway, info panels; centred if the window is wider.
        n = len(self.layout.lanes)
        gauge_w, gap = px(GAUGE_PANEL_W), px(GAP)
        lane_w = min(
            px(MAX_LANE_W), (w - 2 * px(MARGIN) - gauge_w - 2 * gap - px(PANEL_MIN_W)) // n
        )
        lane_w = max(lane_w, 8)
        hw_w = lane_w * n
        panel_w = max(px(200), min(px(PANEL_MAX_W), w - 2 * px(MARGIN) - gauge_w - 2 * gap - hw_w))
        left = max(px(MARGIN), (w - (gauge_w + gap + hw_w + gap + panel_w)) // 2)

        hw_rect = pygame.Rect(left + gauge_w + gap, 0, hw_w, h)
        old_hits = self.highway.hits if hasattr(self, "highway") else {}
        self.highway: Highway = Highway(
            hw_rect, self.layout, self.notes, self.config.scroll_seconds, self.text,
            self.key_labels, self.config.reduce_motion,
        )  # fmt: skip
        self.highway.hits.update(old_hits)
        top = px(MARGIN)
        self.gauge_rect = pygame.Rect(left, top, gauge_w, self.highway.hit_y + px(30) - top)
        self.panel = pygame.Rect(hw_rect.right + gap, top, panel_w, h - 2 * top)
        inner_w = art.inset_of(self.panel, self.text.scale, HUD_FRAME).width - px(8)
        self._map_ahead, self._map_played = self._make_song_map(inner_w)
        self._banner = self._fit_banner(px(BANNER_SIDE))
        self.backdrop = theme.Backdrop((w, h), dim=STAGE_DIM)
        self._shade = pygame.Surface(hw_rect.size, pygame.SRCALPHA)
        self._shade.fill((*ui.LANE_BASE, 190))
        # Backdrop for the count-in number, so notes scrolling past stay out of it.
        d = px(190)
        self._count_disc = art.medal_surface(d, (90, 110, 160), round(self.text.scale, 3)).copy()
        dark = pygame.Surface((d, d), pygame.SRCALPHA)
        pygame.draw.circle(dark, (*ui.LANE_BASE, 235), (d // 2, d // 2), round(d * 0.4))
        self._count_disc.blit(dark, (0, 0))

    def _make_song_map(self, width: int) -> tuple[pygame.Surface, pygame.Surface]:
        """The song as a strip of note density, with section starts marked.

        Returns the "still ahead" and "already played" renderings; drawing
        blends them at the playhead.
        """
        px = self.px
        height, step, gap = px(MAP_H), max(3, px(MAP_BIN)), max(1, px(2))
        bins = max(1, width // step)
        counts = [0] * bins
        span = self.last_note_time or 1.0
        for n in self.notes:
            counts[min(bins - 1, int(n.time / span * bins))] += 1
        peak = max(counts) or 1
        out = []
        for color in (ui.mix(ui.TRACK, ui.TEXT_DIM, 0.45), ui.ACCENT):
            surf = pygame.Surface((width, height))
            surf.fill(art.INSET)
            for i, c in enumerate(counts):
                bar_h = max(px(2), round((height - px(8)) * c / peak)) if c else px(2)
                pygame.draw.rect(
                    surf, color if c else ui.TRACK,
                    pygame.Rect(i * step, height - bar_h, step - gap, bar_h), border_radius=1,
                )  # fmt: skip
            for t in self.section_times:
                x = round(min(max(t / span, 0.0), 1.0) * (width - px(2)))
                pygame.draw.rect(surf, ui.TEXT_DIM, pygame.Rect(x, 0, px(2), px(5)))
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
        audio.load(program, self.lead_in / speed, speed)

    def _frame_at(self, song_time: float) -> int:
        """Where in the audio program a song time is."""
        assert self.audio is not None
        return round((song_time + self.lead_in) / self.practice.speed * self.audio.sample_rate)

    def _sync_audio(self) -> None:
        """Pull the clock onto the sound card's clock."""
        if self.audio is None:
            return
        for song_time, perf_time in self.audio.drain_observations():
            self.clock.observe(song_time, perf_time)
            self.diagnostics.clock_error(self.clock.last_error_s)

    # -- running -------------------------------------------------------------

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
        self.judge.restart(window)
        self.deltas.clear()
        self.highway.hits.clear()
        self.finished = False
        self._finish_wall = None
        self._report = None
        if self.audio is not None:
            voices.shared(voices.STAGE_CLEAR).start_loading(self.audio.sample_rate)
        # Anchor immediately after starting audio; the first audio callback
        # then pins the clock exactly (see _sync_audio).
        if self.audio is not None:
            self.audio.play(self._frame_at(begin))
        self.clock.start(begin)

    # -- practice: speed and loop --------------------------------------------

    @property
    def practising(self) -> bool:
        return self.practice.speed < 1.0 or self.practice.window is not None

    def _practice_key(self, key: int) -> bool:
        """[ and ] change the speed, 1 and 2 mark a loop, 3 clears it, W loops a weak spot."""
        if key not in PRACTICE_KEYS:
            return False
        if self._prep is not None:
            return True  # busy; the keys are ours, but ignored
        p = self.practice
        now = self.clock.now() if self.clock.running or self.clock.paused else 0.0
        if key == pygame.K_LEFTBRACKET:
            p.nudge_speed(-1, time.perf_counter())
        elif key == pygame.K_RIGHTBRACKET:
            p.nudge_speed(+1, time.perf_counter())
        elif key == pygame.K_1:
            p.mark_start(now)
        elif key == pygame.K_2:
            p.mark_end(now)
        elif key == pygame.K_w:
            self._practise_weak_spot()
        elif key == pygame.K_t:
            p.trainer = None if p.trainer is not None else SpeedTrainer()
            self.notice = "" if p.trainer is None else "Speed trainer on: loop a section (1, 2)"
        else:
            p.clear_loop()
        return True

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
        if self.clock.paused or self.finished:
            return now
        due = self.practice.due_speed(wall)
        if due is not None:
            self._change_speed(due)
            return self.clock.now()
        if self.practice.wrap_due(now):
            self.practice.passes += 1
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
            self.audio.play_pcm(voice.pcm, self.config.music_volume / 100)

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
        if self.finished:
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
                    running = False
                elif self.system_event(event):
                    pass
                elif (
                    (
                        event.type == pygame.KEYDOWN
                        and event.key in (pygame.K_ESCAPE, pygame.K_RETURN, pygame.K_SPACE)
                    )
                    or (event.type == pygame.MOUSEBUTTONDOWN and event.button in (1, 3))
                ) and self.skip_clear(time.perf_counter()):
                    pass  # the window gave way to the score; nothing else happens
                elif event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                    # Esc never throws a run away in one press: it pauses first.
                    if self.finished or self.clock.paused:
                        running = False
                    else:
                        self.toggle_pause()
                elif event.type == pygame.KEYDOWN and event.key == pygame.K_RETURN:
                    self.toggle_pause()
                elif event.type == pygame.KEYDOWN and event.key == pygame.K_BACKSPACE:
                    self.start()
                elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 3:
                    # right click: pause or resume; on the results screen, leave
                    if self.finished:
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
            now = self._check_practice(wall, self.clock.now())
            self.used_practice = self.used_practice or self.practising
            if not self.finished and self._prep is None:
                for res in self.judge.update(now):
                    self.highway.register(res.lane, res.judgement, wall)
                if now >= self.end_time:
                    self.finished = True
                    self._finish_wall = wall
                    self._say_stage_clear()

            self.draw(now, wall)
            self.present(idle_hide=True)
            frame_clock.tick(self.config.fps)
            if max_seconds is not None and wall - started >= max_seconds:
                running = False
        if self.audio is not None:
            self.audio.stop()
        return self.judge.stats

    def _drain_hits(self, wall: float) -> None:
        while True:
            try:
                hit = self.hits.get_nowait()
            except queue.Empty:
                return
            self.diagnostics.input_delay(wall - hit.time)
            self._hit_sound(hit)
            lane = self.layout.resolve(hit.lane)
            if lane is None:
                continue
            if self.clock.paused or self.finished:
                self.highway.register(lane, Judgement.STRAY, wall)  # pads still light up
                continue
            res = self.judge.hit(lane, self.clock.to_song_time(hit.time))
            self.highway.register(lane, res.judgement, wall, res.delta_s)
            if res.delta_s is not None:
                self.deltas.append(res.delta_s)

    def _hit_sound(self, hit: HitEvent) -> None:
        """The drum sound for a hit, if the settings ask for one for this source."""
        mode = self.config.hit_sounds
        if self.audio is None or mode == "off" or (mode == "keyboard" and hit.source != "keyboard"):
            return
        self.audio.play_sound(hit.lane, self.config.hit_volume / 100)

    # -- drawing -------------------------------------------------------------

    def draw(self, now: float, wall: float) -> None:
        screen, hw = self.screen, self.highway
        self.backdrop.draw(screen, 0.0)  # still while playing: the notes are what moves
        # The combo number would sit right under the pause and results overlays.
        combo = 0 if self.finished or self.clock.paused else self.judge.stats.combo
        hw.draw(screen, now, wall, self.judge.results, self.grid, combo)
        self._draw_gauge()
        self._draw_panel(now)
        if self._prep is not None:
            self._draw_preparing()
        elif self.finished and self._clearing(wall):
            draw_stage_clear(
                screen, self.text, self.chart.title, wall - (self._finish_wall or wall),
                self.config.reduce_motion,
            )  # fmt: skip
        elif self.finished:
            self._draw_results(now)
        elif self.clock.paused:
            self._draw_paused()
        elif now < 0:
            self._draw_count_in(now)
        if self.diagnostics.visible:
            self._draw_diagnostics()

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
        """Segmented meter of recent form, lit from the bottom, in a steel panel. Display only."""
        px = self.px
        inner = art.panel(self.screen, self.gauge_rect, self.text.scale, frame=HUD_FRAME, cut=14)
        chrome.label(
            self.screen, self.text, "FORM", (inner.centerx, inner.top + px(6)), anchor="midtop"
        )
        r = pygame.Rect(
            inner.left + px(8), inner.top + px(36), inner.width - px(16), inner.height - px(46)
        )
        value = self.judge.gauge.value
        cell_h = r.height / GAUGE_CELLS
        lit = round(value * GAUGE_CELLS)
        for i in range(GAUGE_CELLS):
            cell = pygame.Rect(
                r.left, round(r.bottom - (i + 1) * cell_h) + 1, r.width, max(2, round(cell_h) - 2)
            )
            if i >= lit:
                color = ui.TRACK
            elif i >= GAUGE_CELLS * 0.8:
                color = theme.GOLD
            else:
                color = theme.PINK if i >= GAUGE_CELLS * 0.4 else theme.CYAN
            pygame.draw.rect(self.screen, color, cell, border_radius=px(2))
            if i < lit:  # a highlight along the top of a lit cell
                pygame.draw.line(self.screen, art.shade(color, 0.6), (cell.left + px(2), cell.top),
                                 (cell.right - px(3), cell.top), max(1, px(1)))  # fmt: skip

    def _bar_number(self, t: float) -> int:
        return min(max(bisect_right(self.bar_times, t), 1), max(len(self.bar_times), 1))

    def _section(self, y: int, height: int, accent: ui.Color | None = None) -> pygame.Rect:
        """One steel panel of the right-hand column, `height` tall from `y`. Returns its inset."""
        rect = pygame.Rect(self.panel.left, y, self.panel.width, height)
        inner = art.panel(
            self.screen, rect, self.text.scale, frame=HUD_FRAME, cut=14, accent=accent, rivets=False
        )
        return inner.inflate(-self.px(8), -self.px(8))

    def _panel_plan(self) -> list[tuple[int, Callable[[int, int, float, Stats], None]]]:
        """The right-hand panels that fit, top to bottom, with their heights.
        On a short window the tally goes first, then the timing meter, then the
        accuracy tiles; the song, the score and the input status always stay."""
        px = self.px
        practice = bool(self.practice.describe())
        warn = (self.config.metronome or self.has_music) and self.audio is None
        plan = [
            ("song", px(146 + (60 if practice else 0)), self._draw_song),
            ("score", px(100), self._draw_score),
            ("tiles", px(80), self._draw_tiles),
            ("tally", px(76), self._draw_tally),
            ("timing", px(96), self._draw_timing),
            ("status", px(88 + (26 if warn else 0)), self._draw_status),
        ]
        min_gap = px(4)
        for optional in ("tally", "timing", "tiles"):
            if sum(h for _, h, _ in plan) + (len(plan) - 1) * min_gap <= self.panel.height:
                break
            plan = [p for p in plan if p[0] != optional]
        return [(h, draw) for _, h, draw in plan]

    def _draw_panel(self, now: float) -> None:
        stats, px = self.judge.stats, self.px
        plan = self._panel_plan()
        spare = self.panel.height - sum(h for h, _ in plan)
        gap = max(px(2), min(px(8), spare // max(1, len(plan) - 1)))
        y = self.panel.top
        for height, draw in plan:
            draw(y, height, now, stats)
            y += height + gap

    def _draw_song(self, y: int, height: int, now: float, stats: Stats) -> None:
        """What the song is, where its busy parts are, where we are in it."""
        screen, text, px = self.screen, self.text, self.px
        inner = self._section(y, height, art.GOLD)
        x, top = inner.left, inner.top
        tx, tw = x, inner.width
        banner = self._banner
        if banner is not None:
            screen.blit(banner, (x, top))
            tx, tw = x + banner.get_width() + px(12), inner.width - banner.get_width() - px(12)
        text.draw(screen, text.fit(self.chart.title, ui.TITLE, tw, True), ui.TITLE, (tx, top),
                  theme.TEXT_GLOW, display=True)  # fmt: skip
        if self.chart.artist:
            text.draw(screen, text.fit(self.chart.artist, ui.CAPTION, tw), ui.CAPTION,
                      (tx, top + px(36)), ui.TEXT_DIM)  # fmt: skip
        my = top + max(px(66), (banner.get_height() + px(6)) if banner else 0)
        t = max(now, 0.0)
        progress = min(t / self.last_note_time, 1.0) if self.last_note_time > 0 else 1.0
        map_w, map_h = self._map_ahead.get_size()
        head = round(progress * (map_w - px(2)))
        screen.blit(self._map_ahead, (x, my))
        screen.blit(self._map_played, (x, my), pygame.Rect(0, 0, head, map_h))
        pygame.draw.rect(screen, ui.TEXT, pygame.Rect(x + head, my - px(2), px(2), map_h + px(4)))
        ry = my + map_h + px(6)
        bpm = self.tempo_bpms[max(bisect_right(self.tempo_times, t) - 1, 0)]
        w = text.tabular(screen, f"Bar {self._bar_number(t)}", ui.CAPTION, (x, ry))
        bw = text.tabular(
            screen, f"{bpm:.0f} BPM", ui.CAPTION, (inner.right, ry), ui.TEXT_DIM, "right"
        )
        si = bisect_right(self.section_times, t) - 1
        if si >= 0:
            room = inner.width - w - bw - px(32)
            name = text.fit(self.chart.sections[si].name, ui.CAPTION, room)
            text.draw(screen, name, ui.CAPTION, (x + w + px(16), ry), ui.ACCENT)
        practice = self.practice.describe()
        if practice:
            text.draw(screen, text.fit(practice, ui.CAPTION, inner.width), ui.CAPTION,
                      (x, ry + px(24)), ui.ACCENT)  # fmt: skip
            if self.notice:
                text.draw(screen, text.fit(self.notice, ui.CAPTION, inner.width), ui.CAPTION,
                          (x, ry + px(46)), ui.OK)  # fmt: skip

    def _draw_score(self, y: int, height: int, now: float, stats: Stats) -> None:
        """The score in big gold digits; the unused leading places in dim steel."""
        inner = self._section(y, height)
        chrome.label(self.screen, self.text, "SCORE", inner.topleft)
        score = str(stats.score).rjust(SCORE_DIGITS, "0")
        lead = len(score) - len(str(stats.score)) if stats.score else len(score) - 1
        ui.fancy(self.text, self.screen, score, ui.SCORE, (inner.right, inner.bottom + self.px(6)),
                 anchor="bottomright", tabular=True, faint=lead)  # fmt: skip

    def _draw_tiles(self, y: int, height: int, now: float, stats: Stats) -> None:
        """Accuracy and the best combo so far, side by side."""
        px = self.px
        half = (self.panel.width - px(8)) // 2
        judged = stats.perfect + stats.good + stats.miss
        accuracy = f"{stats.accuracy * 100:.1f}%" if judged else "--"
        tiles = (
            ("ACCURACY", accuracy, ui.CHROME_FILL),
            ("MAX COMBO", str(stats.max_combo), ui.GOLD_FILL),
        )
        for i, (name, value, fill) in enumerate(tiles):
            rect = pygame.Rect(self.panel.left + i * (half + px(8)), y, half, height)
            inner = art.panel(
                self.screen, rect, self.text.scale, frame=HUD_FRAME, cut=12, rivets=False
            )
            inner = inner.inflate(-px(8), -px(8))
            chrome.label(self.screen, self.text, name, inner.topleft)
            ui.fancy(
                self.text,
                self.screen,
                value,
                ui.VALUE,
                (inner.left, inner.bottom + px(4)),
                fill,
                "bottomleft",
                outline=(8, 10, 24),
                tabular=True,
            )

    def _draw_tally(self, y: int, height: int, now: float, stats: Stats) -> None:
        """Judgement counts, two by two: the count sits right beside its name."""
        screen, text, px = self.screen, self.text, self.px
        inner = self._section(y, height)
        rows = [
            ("PERFECT", stats.perfect, Judgement.PERFECT),
            ("GOOD", stats.good, Judgement.GOOD),
            ("MISS", stats.miss, Judgement.MISS),
            ("STRAY", stats.stray, Judgement.STRAY),
        ]
        col = inner.width // 2
        for i, (name, count, judgement) in enumerate(rows):
            x = inner.left + (i % 2) * col
            cy = inner.top + px(14) + (i // 2) * px(32)
            text.draw(
                screen,
                name,
                ui.CAPTION,
                (x, cy),
                ui.JUDGE_COLORS[judgement],
                "midleft",
                display=True,
            )
            text.tabular(
                screen, str(count), ui.BODY, (x + col - px(16), cy - px(13)), align="right"
            )

    def _draw_timing(self, y: int, height: int, now: float, stats: Stats) -> None:
        inner = self._section(y, height)
        ui.timing_meter(
            self.screen, self.text, pygame.Rect(inner.left, inner.top, inner.width, inner.height),
            tuple(self.deltas), self.config.windows.perfect_s, self.config.windows.good_s,
            TIMING_HISTORY,
        )  # fmt: skip

    def _draw_status(self, y: int, height: int, now: float, stats: Stats) -> None:
        """Input status and the controls that apply right now."""
        screen, text, px = self.screen, self.text, self.px
        inner = self._section(y, height)
        x, cy = inner.left, inner.top + px(12)
        if (self.config.metronome or self.has_music) and self.audio is None:
            warning = text.fit("No audio device found, so there is no click or music", ui.CAPTION,
                               inner.width)  # fmt: skip
            text.draw(screen, warning, ui.CAPTION, (x, cy), ui.WARN, "midleft")
            cy += px(28)
        chrome.led(screen, text, (x + px(8), cy), self.midi_connected)
        status = text.fit(self.midi_status, ui.CAPTION + 2, inner.width - px(26))
        text.draw(screen, status, ui.CAPTION + 2, (x + px(24), cy), ui.TEXT, "midleft")
        if self.finished:
            hints = "Backspace retry    Esc quit"
        elif self.clock.paused:
            hints = "Enter resume    Backspace restart    Esc quit"
        else:
            hints = "Esc pause    Backspace restart    F11 fullscreen"
        chrome.key_hints_block(screen, text, hints, (x, cy + px(32)), inner.width, px(32))

    def _highway_point(self, fraction: float) -> tuple[int, int]:
        hw = self.highway
        return hw.rect.centerx, round(hw.rect.top + (hw.hit_y - hw.rect.top) * fraction)

    def _draw_count_in(self, now: float) -> None:
        """Count the clicks as they sound: 1, 2, 3, 4."""
        counted = sum(1 for t in self.count_in if t <= now + 0.02)
        center = self._highway_point(0.42)
        if counted:
            self.screen.blit(self._count_disc, self._count_disc.get_rect(center=center))
            ui.fancy(
                self.text,
                self.screen,
                str(counted),
                ui.DISPLAY,
                (center[0], center[1] + self.px(4)),
                anchor="center",
            )
        else:
            ui.fancy(self.text, self.screen, "GET READY", ui.VALUE + 12, center, anchor="center",
                     glow=(255, 150, 40))  # fmt: skip

    def _overlay_card(self, height: int) -> pygame.Rect:
        """Dim the highway and put a steel card over it. Returns the card's inset."""
        self.screen.blit(self._shade, self.highway.rect.topleft)
        cx, cy = self._highway_point(0.42)
        card = pygame.Rect(0, 0, self.highway.rect.width - self.px(16), height)
        card.center = (cx, cy)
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

    def _draw_paused(self) -> None:
        px, text = self.px, self.text
        lines = (
            "Enter resume    Backspace restart    Esc quit",
            "[ ] speed    1 2 loop start and end    3 clear loop    T speed trainer"
            + ("    W weak spot" if self._weak else ""),
        )
        width = self.highway.rect.width - px(80)
        count = sum(len(chrome.hint_lines(text, line, width)) for line in lines)
        inner = self._overlay_card(px(150) + count * px(36))
        ui.fancy(
            text,
            self.screen,
            "PAUSED",
            ui.SCORE,
            (inner.centerx, inner.top + px(60)),
            anchor="center",
            glow=(255, 150, 40),
        )
        y = inner.top + px(128)
        for line in lines:
            n = chrome.key_hints_block(self.screen, text, line, (inner.centerx, y), width, px(36),
                                       "center", ui.TEXT)  # fmt: skip
            y += n * px(36)

    def _results_hints(self) -> str:
        hints = "Backspace retry    Esc quit"
        if self._weak:
            hints = f"W practise {self._spot_name(self._weak[0])}    " + hints
        return hints

    def _draw_results(self, now: float) -> None:
        if self._report is None:
            self._report = build_report(self.judge, self.bar_times)
            self._weak = self._report.weak_spots()
            self._weak_i = 0
        letter = grade(self.judge.stats.accuracy)
        draw_results(
            self.screen, self.text, self._report, self.judge.stats, letter,
            GRADE_COLORS[letter], self.config.windows, self._results_hints(),
            self.chart.title, self.backdrop,
        )  # fmt: skip
