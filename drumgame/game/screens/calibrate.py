"""The calibration screen: hit along with a steady click, get an offset.

It runs its own clock with the offset forced to 0, so the result is the
absolute `audio.offset_ms` to use, not a correction on top of the current one.
"""

from __future__ import annotations

import queue
import time
from bisect import bisect_right

import pygame

from drumgame.chart.model import Chart, Note, TempoEvent, TimeSigEvent
from drumgame.chart.timing import chart_tempo_map
from drumgame.config import Config
from drumgame.game import ui
from drumgame.game.audio import AudioEngine, build_program
from drumgame.game.calibration import Calibration, analyze, pair_hits
from drumgame.game.clock import SongClock
from drumgame.game.display import current_surface, open_display
from drumgame.game.metronome import click_schedule
from drumgame.input.events import HitEvent
from drumgame.input.keyboard_in import KeyboardInput

BPM = 90.0  # slow enough that a beat is 667 ms, far wider than the pairing window
WARMUP_BEATS = 4  # clicks after the count-in whose hits are not counted
COUNTED_BEATS = 32
END_PAD_S = 0.8
PULSE_S = 0.28  # how long the circle takes to fade after a click
LIVE_AFTER = 4  # hits before the running reading appears


class CalibrateScreen:
    def __init__(
        self,
        screen: pygame.Surface,
        config: Config,
        hits: queue.Queue[HitEvent],
        keyboard: KeyboardInput,
        midi_status: str,
        midi_connected: bool,
        audio: AudioEngine | None = None,
    ) -> None:
        self.config = config
        self.hits = hits
        self.keyboard = keyboard
        self.midi_status = midi_status
        self.midi_connected = midi_connected
        self.fullscreen = bool(screen.get_flags() & pygame.FULLSCREEN)

        beats = WARMUP_BEATS + COUNTED_BEATS
        chart = Chart(
            title="Calibration",
            tempos=[TempoEvent(0, BPM)],
            time_signatures=[TimeSigEvent(0, 4, 4)],
            notes=[Note(b * 480, "kick") for b in range(beats)],  # only sets the length
        )
        self.lead_in, clicks = click_schedule(chart, chart_tempo_map(chart), count_in_beats=4)
        self.click_times = sorted(t for t, _ in clicks)
        self.count_in = [t for t in self.click_times if t < 0]
        self.beat_s = 60.0 / BPM
        self.first_counted = WARMUP_BEATS * self.beat_s - 0.5 * self.beat_s
        self.end_time = self.click_times[-1] + END_PAD_S

        # The same engine and path the game plays through, so what is measured
        # is what the game will do.
        self.audio = audio
        if audio is not None:
            audio.load(build_program(audio.sample_rate, self.lead_in, clicks), self.lead_in)

        self.clock = SongClock(0.0)
        self.hit_times: list[float] = []
        self.result: Calibration | None = None
        self.accepted = False
        self.set_screen(screen)

    def set_screen(self, screen: pygame.Surface) -> None:
        self.screen = screen
        w, h = screen.get_size()
        self.text = ui.Text(ui.fit_scale(w, h, self.config.ui_scale))

    def toggle_fullscreen(self) -> None:
        self.fullscreen = not self.fullscreen
        self.set_screen(open_display(self.config.width, self.config.height, self.fullscreen))

    # -- running -------------------------------------------------------------

    def start(self) -> None:
        while True:  # drop hits made before the run started
            try:
                self.hits.get_nowait()
            except queue.Empty:
                break
        self.hit_times.clear()
        self.result = None
        if self.audio is not None:
            self.audio.play()
        self.clock.start(-self.lead_in)

    def run(self, max_seconds: float | None = None) -> tuple[Calibration | None, bool]:
        """Run until the player leaves. Returns the result (None if the run
        never finished) and whether they chose to keep it."""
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
                    running = False
                elif event.type == pygame.KEYDOWN and event.key == pygame.K_F11:
                    self.toggle_fullscreen()
                elif event.type == pygame.KEYDOWN and event.key == pygame.K_RETURN:
                    if self.result is not None and self.result.reliable:
                        self.accepted = True
                        running = False
                elif event.type == pygame.KEYDOWN and event.key == pygame.K_r:
                    self.start()
                else:
                    self.keyboard.handle_event(event)

            if self.audio is not None:
                for song_time, perf_time in self.audio.drain_observations():
                    self.clock.observe(song_time, perf_time)
            now = self.clock.now()
            self._drain_hits(finished=self.result is not None)
            if self.result is None and now >= self.end_time:
                self.result = analyze(self.click_times, self.hit_times, self.first_counted)

            self.draw(now)
            pygame.display.flip()
            frame_clock.tick(self.config.fps)
            if max_seconds is not None and time.perf_counter() - started >= max_seconds:
                running = False
        if self.audio is not None:
            self.audio.stop()
        return self.result, self.accepted

    def _drain_hits(self, finished: bool) -> None:
        while True:
            try:
                hit = self.hits.get_nowait()
            except queue.Empty:
                return
            if not finished:
                self.hit_times.append(self.clock.to_song_time(hit.time))

    # -- drawing -------------------------------------------------------------

    def _live(self) -> tuple[float, int] | None:
        """Running median (ms, late is positive) and count, once there is enough."""
        paired = pair_hits(self.click_times, self.hit_times)
        deltas = sorted(d for k, d in paired.items() if self.click_times[k] >= self.first_counted)
        if len(deltas) < LIVE_AFTER:
            return None
        mid = len(deltas) // 2
        median = deltas[mid] if len(deltas) % 2 else (deltas[mid - 1] + deltas[mid]) / 2
        return median * 1000, len(deltas)

    def draw(self, now: float) -> None:
        screen, text, px = self.screen, self.text, self.text.px
        w, h = screen.get_size()
        cx = w // 2
        screen.fill(ui.BG)
        text.draw(screen, "Latency calibration", ui.TITLE, (cx, px(52)), anchor="midtop")
        text.draw(
            screen,
            text.fit("Hit any pad on every click. Stay with the sound.", ui.BODY, w - px(64)),
            ui.BODY, (cx, px(100)), ui.TEXT_DIM, "midtop",
        )  # fmt: skip

        center = (cx, round(h * 0.44))
        self._draw_pulse(now, center)
        if self.result is None:
            self._draw_progress(now, center)
        else:
            self._draw_result(self.result, center)
        self._draw_footer()

    def _draw_pulse(self, now: float, center: tuple[int, int]) -> None:
        px = self.text.px
        i = bisect_right(self.click_times, now) - 1
        k = 0.0
        if i >= 0 and self.result is None:
            k = 1.0 - ui.ease_out((now - self.click_times[i]) / PULSE_S)
        radius = px(120)
        pygame.draw.circle(self.screen, ui.mix(ui.PANEL, ui.ACCENT, 0.85 * k), center, radius)
        pygame.draw.circle(self.screen, ui.PANEL_EDGE, center, radius, max(1, px(2)))

    def _draw_progress(self, now: float, center: tuple[int, int]) -> None:
        screen, text, px = self.screen, self.text, self.text.px
        if now < 0:
            counted = sum(1 for t in self.count_in if t <= now + 0.02)
            label = str(counted) if counted else "Get ready"
            text.draw(screen, label, ui.DISPLAY if counted else ui.VALUE, center, anchor="center")
        else:
            beat = min(int(now / self.beat_s) + 1, WARMUP_BEATS + COUNTED_BEATS)
            text.draw(screen, f"{beat} / {WARMUP_BEATS + COUNTED_BEATS}", ui.VALUE, center,
                      anchor="center")  # fmt: skip
        y = center[1] + px(150)
        live = self._live()
        if live is None:
            msg = "Warming up" if now < self.first_counted else "Listening..."
            text.draw(screen, msg, ui.BODY, (center[0], y), ui.TEXT_DIM, "midtop")
        else:
            ms, n = live
            side = "late" if ms > 0 else "early"
            label = "On the beat" if abs(ms) < 5 else f"{abs(ms):.0f} ms {side} so far"
            text.draw(screen, label, ui.TITLE, (center[0], y), anchor="midtop")
            text.draw(screen, f"{n} hits counted", ui.CAPTION, (center[0], y + px(44)),
                      ui.TEXT_DIM, "midtop")  # fmt: skip

    def _draw_result(self, r: Calibration, center: tuple[int, int]) -> None:
        screen, text, px = self.screen, self.text, self.text.px
        w = screen.get_width()
        if r.reliable:
            sign = "+" if r.offset_ms > 0 else ""
            text.draw(screen, f"{sign}{r.offset_ms}", ui.SCORE, center, anchor="center")
            y = center[1] + px(150)
            text.draw(
                screen, "ms  suggested offset", ui.BODY, (center[0], y), ui.TEXT_DIM, "midtop"
            )
            side = "late" if r.median_ms > 0 else "early"
            if abs(r.median_ms) < 5:
                detail = "You were on the beat already."
            else:
                detail = f"You landed {abs(r.median_ms):.0f} ms {side} on average"
            detail += f" (spread {r.spread_ms:.0f} ms over {r.used} hits)"
            text.draw(screen, text.fit(detail, ui.CAPTION + 2, w - px(64)), ui.CAPTION + 2,
                      (center[0], y + px(40)), ui.TEXT, "midtop")  # fmt: skip
        else:
            text.draw(screen, "Try again", ui.VALUE, center, anchor="center")
            y = center[1] + px(150)
            text.draw(screen, text.fit(r.problem or "", ui.BODY, w - px(64)), ui.BODY,
                      (center[0], y), ui.WARN, "midtop")  # fmt: skip

    def _draw_footer(self) -> None:
        screen, text, px = self.screen, self.text, self.text.px
        w, h = screen.get_size()
        y = h - px(76)
        dot = ui.OK if self.midi_connected else ui.WARN
        status = text.fit(self.midi_status, ui.CAPTION + 2, w - px(120))
        sw = text.font(ui.CAPTION + 2).size(status)[0]
        left = (w - sw - px(20)) // 2
        pygame.draw.circle(screen, dot, (left + px(6), y + px(12)), px(5))
        text.draw(screen, status, ui.CAPTION + 2, (left + px(20), y))
        if self.audio is None:
            text.draw(screen, "No audio device found: there is no click to follow",
                      ui.CAPTION, (w // 2, y - px(30)), ui.WARN, "midtop")  # fmt: skip
        elif not self.midi_connected:
            text.draw(screen, "Keyboard hits are timed once per frame: calibrate on the kit",
                      ui.CAPTION, (w // 2, y - px(30)), ui.WARN, "midtop")  # fmt: skip
        if self.result is None:
            hints = "R restart    Esc quit without saving"
        elif self.result.reliable:
            hints = "Enter save    R try again    Esc quit without saving"
        else:
            hints = "R try again    Esc quit"
        text.draw(screen, hints, ui.CAPTION, (w // 2, y + px(30)), ui.TEXT_DIM, "midtop")
