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

import pygame

from drumgame.chart.model import Chart
from drumgame.chart.simplify import collapse_lanes
from drumgame.chart.timing import beat_grid, chart_tempo_map, resolve_notes
from drumgame.config import Config
from drumgame.game import ui
from drumgame.game.audio import AudioEngine, build_program
from drumgame.game.clock import SongClock
from drumgame.game.diagnostics import Diagnostics
from drumgame.game.display import current_surface, open_display
from drumgame.game.highway import Highway
from drumgame.game.judge import Judge, Judgement, Stats, grade
from drumgame.game.metronome import click_schedule
from drumgame.game.practice import Practice
from drumgame.game.stretch import stretch
from drumgame.input.events import HitEvent
from drumgame.input.keyboard_in import KeyboardInput

END_PAD_S = 2.0
MARGIN = 32
GAUGE_W = 16
GAUGE_CELLS = 24
GAUGE_LOW = 0.25  # below this the gauge turns to the warning colour
PANEL_MIN_W = 400
PANEL_MAX_W = 470
MAX_LANE_W = 96
TIMING_HISTORY = 24
MAP_H = 44  # song map height
BANNER_SIDE = 76  # the banner fits a square this big, beside the title
STRETCH_CACHE = 3  # stretched copies of the song kept, most recent first out
MAP_BIN = 6  # width of one song-map column, including its 2 px gap
GRADE_COLORS = {"S": ui.JUDGE_COLORS[Judgement.PERFECT], "A": ui.OK, "B": ui.ACCENT,
                "C": ui.WARN, "D": ui.JUDGE_COLORS[Judgement.MISS]}  # fmt: skip


class PlayScreen:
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
    ) -> None:
        """`audio` plays the click and `music` (decoded PCM, see
        `audio.load_music`); without it the game runs silent on the CPU clock.
        `speed` (0.5 to 1) starts in practice mode at that fraction of full speed."""
        self.chart = chart
        self.config = config
        self.hits = hits
        self.keyboard = keyboard
        self.midi_status = midi_status
        self.midi_connected = midi_connected
        self.layout = config.layout
        self.fullscreen = bool(screen.get_flags() & pygame.FULLSCREEN)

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
        self.finished = False
        self.failed = False
        self.set_screen(screen)

    # -- layout --------------------------------------------------------------

    def set_screen(self, screen: pygame.Surface) -> None:
        """Lay everything out for this surface. Called again whenever the
        window is resized or switches to or from fullscreen."""
        self.screen = screen
        w, h = screen.get_size()
        self.text = ui.Text(ui.fit_scale(w, h, self.config.ui_scale))
        px = self.px = self.text.px

        # Left to right: gauge, highway, info panel; centred if the window is wider.
        n = len(self.layout.lanes)
        gauge_gap = px(GAUGE_W + 12)
        lane_w = min(px(MAX_LANE_W), (w - px(3 * MARGIN) - gauge_gap - px(PANEL_MIN_W)) // n)
        lane_w = max(lane_w, 8)
        hw_w = lane_w * n
        panel_w = max(px(200), min(px(PANEL_MAX_W), w - px(3 * MARGIN) - gauge_gap - hw_w))
        left = max(px(MARGIN), (w - (gauge_gap + hw_w + px(MARGIN) + panel_w)) // 2)

        hw_rect = pygame.Rect(left + gauge_gap, 0, hw_w, h)
        old_hits = self.highway.hits if hasattr(self, "highway") else {}
        self.highway: Highway = Highway(
            hw_rect, self.layout, self.notes, self.config.scroll_seconds, self.text,
            self.key_labels, self.config.reduce_motion,
        )  # fmt: skip
        self.highway.hits.update(old_hits)
        top = px(MARGIN)
        self.gauge_rect = pygame.Rect(left, top, px(GAUGE_W), self.highway.hit_y - top)
        self.panel = pygame.Rect(hw_rect.right + px(MARGIN), top, panel_w, h - 2 * top)
        self._map_ahead, self._map_played = self._make_song_map(self.panel.width)
        self._banner = self._fit_banner(px(BANNER_SIDE))
        self._shade = pygame.Surface(hw_rect.size, pygame.SRCALPHA)
        self._shade.fill((*ui.BG, 185))
        # Backdrop for the count-in number, so notes scrolling past stay out of it.
        r = px(95)
        self._count_disc = pygame.Surface((2 * r, 2 * r), pygame.SRCALPHA)
        pygame.draw.circle(self._count_disc, (*ui.BG, 215), (r, r), r)

    def toggle_fullscreen(self) -> None:
        self.fullscreen = not self.fullscreen
        self.set_screen(open_display(self.config.width, self.config.height, self.fullscreen))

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
            surf.fill(ui.BG)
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
        self.failed = False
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
        """[ and ] change the speed, 1 and 2 mark a loop, 3 clears it."""
        keys = (pygame.K_LEFTBRACKET, pygame.K_RIGHTBRACKET, pygame.K_1, pygame.K_2, pygame.K_3)
        if key not in keys:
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
        else:
            p.clear_loop()
        return True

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
            self.start()
            return self.clock.now()
        return now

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

    def _fail(self) -> None:
        """The gauge ran out: stop the song where it is."""
        self.failed = self.finished = True
        self.clock.pause()
        if self.audio is not None:
            self.audio.stop()

    def run(self, max_seconds: float | None = None) -> Stats:
        """Run until the player quits. `max_seconds` caps wall time (for tests)."""
        frame_clock = pygame.time.Clock()
        started = time.perf_counter()
        self.start()
        running = True
        while running:
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    running = False
                elif event.type == pygame.VIDEORESIZE:
                    self.set_screen(current_surface())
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
                elif event.type == pygame.KEYDOWN and event.key == pygame.K_F11:
                    self.toggle_fullscreen()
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
                if self.config.can_fail and not self.practising and self.judge.gauge.empty:
                    self._fail()
                elif now >= self.end_time:
                    self.finished = True

            self.draw(now, wall)
            pygame.display.flip()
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

    # -- drawing -------------------------------------------------------------

    def draw(self, now: float, wall: float) -> None:
        screen, hw = self.screen, self.highway
        screen.fill(ui.BG)
        # The combo number would sit right under the pause and results overlays.
        combo = 0 if self.finished or self.clock.paused else self.judge.stats.combo
        hw.draw(screen, now, wall, self.judge.results, self.grid, combo)
        self._draw_gauge()
        self._draw_panel(now)
        if self._prep is not None:
            self._draw_preparing()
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
        sizes = [text.font(ui.CAPTION).size(line) for line in lines]
        pad = px(10)
        w = max(s[0] for s in sizes) + 2 * pad
        line_h = max(s[1] for s in sizes) + px(2)
        card = pygame.Surface((w, line_h * len(lines) + 2 * pad), pygame.SRCALPHA)
        card.fill((*ui.BG, 215))
        self.screen.blit(card, (px(8), px(8)))
        for i, line in enumerate(lines):
            text.draw(
                self.screen, line, ui.CAPTION, (px(8) + pad, px(8) + pad + i * line_h), ui.TEXT_DIM
            )

    def _draw_gauge(self) -> None:
        """Segmented meter of recent form, lit from the bottom. It turns to
        the warning colour when nearly empty, which is when the song fails."""
        r, value = self.gauge_rect, self.judge.gauge.value
        cell_h = r.height / GAUGE_CELLS
        lit = round(value * GAUGE_CELLS)
        low = self.config.can_fail and value < GAUGE_LOW
        for i in range(GAUGE_CELLS):
            cell = pygame.Rect(
                r.left, round(r.bottom - (i + 1) * cell_h) + 1, r.width, max(2, round(cell_h) - 2)
            )
            if i >= lit:
                color = ui.TRACK
            elif low:
                color = ui.JUDGE_COLORS[Judgement.MISS]
            elif i >= GAUGE_CELLS * 0.8:
                color = ui.JUDGE_COLORS[Judgement.PERFECT]
            else:
                color = ui.OK
            pygame.draw.rect(self.screen, color, cell, border_radius=self.px(2))

    def _bar_number(self, t: float) -> int:
        return min(max(bisect_right(self.bar_times, t), 1), max(len(self.bar_times), 1))

    def _draw_panel(self, now: float) -> None:
        screen, text, stats, p, px = self.screen, self.text, self.judge.stats, self.panel, self.px
        x, y = p.left, p.top

        # Score, then accuracy and best combo as one quiet line beneath it.
        score = str(stats.score).rjust(7, "0")
        lead = len(score) - len(str(stats.score)) if stats.score else len(score) - 1
        text.tabular(screen, score, ui.SCORE, (x - px(2), y - px(12)), faint=lead)
        y += px(74)
        judged = stats.perfect + stats.good + stats.miss
        accuracy = f"{stats.accuracy * 100:.1f}%" if judged else "--"
        w = text.tabular(screen, accuracy, ui.BODY, (x, y))
        text.draw(screen, " accuracy", ui.BODY, (x + w, y), ui.TEXT_DIM)
        text.draw(screen, "max combo", ui.BODY, (p.right, y), ui.TEXT_DIM, "topright")
        label_w = text.font(ui.BODY).size("max combo ")[0]
        text.tabular(screen, str(stats.max_combo), ui.BODY, (p.right - label_w, y), align="right")

        # The song: what it is, where its busy parts are, where we are in it.
        y += px(60)
        banner = self._banner
        tx, tw, top = x, p.width, y
        if banner is not None:
            screen.blit(banner, (x, y))
            tx, tw = x + banner.get_width() + px(16), p.width - banner.get_width() - px(16)
        text.draw(screen, text.fit(self.chart.title, ui.TITLE, tw), ui.TITLE, (tx, y))
        y += px(34)
        if self.chart.artist:
            text.draw(
                screen, text.fit(self.chart.artist, ui.CAPTION, tw), ui.CAPTION, (tx, y),
                ui.TEXT_DIM,
            )  # fmt: skip
        y += px(32)
        if banner is not None:
            y = max(y, top + banner.get_height() + px(12))
        t = max(now, 0.0)
        progress = min(t / self.last_note_time, 1.0) if self.last_note_time > 0 else 1.0
        map_h = self._map_ahead.get_height()
        head = round(progress * (p.width - px(2)))
        screen.blit(self._map_ahead, (x, y))
        screen.blit(self._map_played, (x, y), pygame.Rect(0, 0, head, map_h))
        pygame.draw.rect(screen, ui.TEXT, pygame.Rect(x + head, y, px(2), map_h))
        y += map_h + px(8)
        bpm = self.tempo_bpms[max(bisect_right(self.tempo_times, t) - 1, 0)]
        w = text.tabular(screen, f"Bar {self._bar_number(t)}", ui.CAPTION, (x, y))
        bw = text.tabular(screen, f"{bpm:.0f} BPM", ui.CAPTION, (p.right, y), ui.TEXT_DIM, "right")
        si = bisect_right(self.section_times, t) - 1
        if si >= 0:
            room = p.width - w - bw - px(32)
            name = text.fit(self.chart.sections[si].name, ui.CAPTION, room)
            text.draw(screen, name, ui.CAPTION, (x + w + px(16), y), ui.ACCENT)

        practice = self.practice.describe()
        if practice:
            text.draw(screen, text.fit(practice, ui.CAPTION, p.width), ui.CAPTION,
                      (x, y + px(26)), ui.ACCENT)  # fmt: skip

        # Judgement tallies: the count sits right beside its name.
        y += px(52)
        rows = [
            ("Perfect", stats.perfect, Judgement.PERFECT),
            ("Good", stats.good, Judgement.GOOD),
            ("Miss", stats.miss, Judgement.MISS),
            ("Stray", stats.stray, Judgement.STRAY),
        ]
        for name, count, judgement in rows:
            text.draw(screen, name, ui.BODY, (x, y), ui.JUDGE_COLORS[judgement])
            text.tabular(screen, str(count), ui.BODY, (x + px(150), y), align="right")
            y += px(28)

        self._draw_timing(pygame.Rect(x, y + px(24), p.width, px(70)))

        # Input status and the controls that apply right now, bottom-aligned.
        by = p.bottom - px(52)
        if (self.config.metronome or self.has_music) and self.audio is None:
            warning = text.fit(
                "No audio device found, so there is no click or music", ui.CAPTION, p.width
            )
            text.draw(screen, warning, ui.CAPTION, (x, by - px(28)), ui.WARN)
        dot = ui.OK if self.midi_connected else ui.WARN
        pygame.draw.circle(screen, dot, (x + px(6), by + px(12)), px(5))
        status = text.fit(self.midi_status, ui.CAPTION + 2, p.width - px(22))
        text.draw(screen, status, ui.CAPTION + 2, (x + px(20), by))
        if self.finished:
            hints = "Backspace retry    Esc quit"
        elif self.clock.paused:
            hints = "Enter resume    Backspace restart    Esc quit"
        else:
            hints = "Esc pause    Backspace restart    F11 fullscreen"
        text.draw(screen, text.fit(hints, ui.CAPTION, p.width), ui.CAPTION, (x, by + px(30)),
                  ui.TEXT_DIM)  # fmt: skip

    def _draw_timing(self, r: pygame.Rect) -> None:
        """Recent hits on an early-to-late scale, with their average in words."""
        screen, text, win, px = self.screen, self.text, self.config.windows, self.px
        if self.deltas:
            avg = sum(self.deltas) / len(self.deltas) * 1000
            side = "late" if avg > 0 else "early"
            label = "On the beat" if abs(avg) < 5 else f"{abs(avg):.0f} ms {side} on average"
            text.tabular(screen, label, ui.CAPTION, r.topleft)
        else:
            empty = text.fit("Timing appears here once you hit a note", ui.CAPTION, r.width)
            text.draw(screen, empty, ui.CAPTION, r.topleft, ui.TEXT_DIM)
        track = pygame.Rect(r.left, r.top + px(28), r.width, px(18))
        pygame.draw.rect(screen, ui.TRACK, track, border_radius=px(4))
        half = track.width / 2
        perfect_w = round(half * win.perfect_s / win.good_s)
        zone = pygame.Rect(track.centerx - perfect_w, track.top, perfect_w * 2, track.height)
        pygame.draw.rect(screen, ui.mix(ui.TRACK, ui.JUDGE_COLORS[Judgement.PERFECT], 0.16), zone)
        pygame.draw.line(
            screen, ui.TEXT_DIM, (track.centerx, track.top - px(3)),
            (track.centerx, track.bottom + px(2)), max(1, px(1)),
        )  # fmt: skip
        count = len(self.deltas)
        for i, delta in enumerate(self.deltas):  # oldest first, so the newest sits on top
            k = max(-1.0, min(1.0, delta / win.good_s))
            tx = round(track.centerx + k * (half - px(2)))
            judgement = Judgement.PERFECT if abs(delta) <= win.perfect_s else Judgement.GOOD
            age = (count - 1 - i) / TIMING_HISTORY
            color = ui.mix(ui.JUDGE_COLORS[judgement], ui.TRACK, 0.75 * age)
            pygame.draw.line(
                screen, color, (tx, track.top + px(2)), (tx, track.bottom - px(3)), px(3)
            )
        text.draw(screen, "early", ui.CAPTION, (track.left, track.bottom + px(4)), ui.TEXT_DIM)
        text.draw(
            screen, "late", ui.CAPTION, (track.right, track.bottom + px(4)), ui.TEXT_DIM,
            "topright",
        )  # fmt: skip

    def _highway_point(self, fraction: float) -> tuple[int, int]:
        hw = self.highway
        return hw.rect.centerx, round(hw.rect.top + (hw.hit_y - hw.rect.top) * fraction)

    def _draw_count_in(self, now: float) -> None:
        """Count the clicks as they sound: 1, 2, 3, 4."""
        counted = sum(1 for t in self.count_in if t <= now + 0.02)
        center = self._highway_point(0.36)
        if counted:
            self.screen.blit(self._count_disc, self._count_disc.get_rect(center=center))
            self.text.draw(self.screen, str(counted), ui.DISPLAY, center, anchor="center")
        else:
            self.text.draw(self.screen, "Get ready", ui.VALUE, center, anchor="center")

    def _draw_preparing(self) -> None:
        self.screen.blit(self._shade, self.highway.rect.topleft)
        cx, cy = self._highway_point(0.4)
        speed = self._prep[0] if self._prep else self.practice.speed
        self.text.draw(
            self.screen, f"Preparing {speed * 100:.0f}% speed", ui.VALUE, (cx, cy), anchor="center"
        )
        dots = "." * (int(time.perf_counter() * 3) % 4)
        self.text.draw(
            self.screen, f"Stretching the song{dots}", ui.CAPTION,
            (cx - self.px(80), cy + self.px(44)), ui.TEXT_DIM,
        )  # fmt: skip

    def _draw_paused(self) -> None:
        self.screen.blit(self._shade, self.highway.rect.topleft)
        cx, cy = self._highway_point(0.4)
        self.text.draw(self.screen, "Paused", ui.SCORE, (cx, cy), anchor="center")
        width = self.highway.rect.width - self.px(24)
        for i, line in enumerate((
            "Enter resume    Backspace restart    Esc quit",
            "[ ] speed    1 2 loop start and end    3 clear loop",
        )):  # fmt: skip
            self.text.draw(
                self.screen, self.text.fit(line, ui.CAPTION, width), ui.CAPTION,
                (cx, cy + self.px(60 + 28 * i)), ui.TEXT_DIM, "center",
            )  # fmt: skip

    def _draw_results(self, now: float) -> None:
        screen, text, stats, hw, px = (
            self.screen,
            self.text,
            self.judge.stats,
            self.highway,
            self.px,
        )
        screen.blit(self._shade, hw.rect.topleft)
        card = pygame.Rect(0, 0, min(px(460), hw.rect.width - px(40)), px(300))
        card.center = self._highway_point(0.5)
        ui.panel(screen, card, px(10))
        cx, top, inner = card.centerx, card.top, card.width - px(32)

        def line(s: str, size: int, y: int, color: ui.Color = ui.TEXT) -> None:
            text.draw(screen, text.fit(s, size, inner), size, (cx, top + px(y)), color, "center")

        summary = f"{stats.score} points    max combo {stats.max_combo}    {stats.miss} missed"
        if stats.total == 0:
            # Nothing was playable, so a grade would be a lie.
            line("No notes to play", ui.VALUE, 110)
            line("This chart has no notes in the lanes shown.", ui.CAPTION, 160, ui.TEXT_DIM)
            line("Check the import warnings.", ui.CAPTION, 186, ui.TEXT_DIM)
        elif self.failed:
            line("Failed", ui.SCORE, 92, ui.JUDGE_COLORS[Judgement.MISS])
            bars = max(len(self.bar_times) - 1, 1)
            reached = min(self._bar_number(max(now, 0.0)), bars)
            line(f"The gauge ran out at bar {reached} of {bars}", ui.BODY, 170)
            line(summary, ui.CAPTION + 2, 212, ui.TEXT_DIM)
        else:
            letter = grade(stats.accuracy)
            line(letter, ui.GRADE, 92, GRADE_COLORS[letter])
            line(f"{stats.accuracy * 100:.1f}% accuracy", ui.TITLE, 180)
            line(summary, ui.CAPTION + 2, 220, ui.TEXT_DIM)
        line("Backspace retry    Esc quit", ui.CAPTION, 272, ui.TEXT_DIM)
