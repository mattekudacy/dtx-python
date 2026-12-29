"""The calibration screen: hit along with a steady click, get an offset.

It runs its own clock with the offset forced to 0, so the result is the
absolute `audio.offset_ms` to use, not a correction on top of the current one.

After that an optional second pass measures the screen: the same beat, silent,
as notes falling to a line. How late those are hit is `video.visual_offset_ms`.
"""

from __future__ import annotations

import queue
import time
from bisect import bisect_right

import pygame

from drumgame.chart.model import Chart, Note, TempoEvent, TimeSigEvent
from drumgame.chart.timing import chart_tempo_map
from drumgame.config import Config
from drumgame.game import art, chrome, theme, ui
from drumgame.game.audio import AudioEngine, build_program
from drumgame.game.calibration import Calibration, analyze, pair_hits
from drumgame.game.clock import SongClock
from drumgame.game.metronome import click_schedule
from drumgame.game.screens.base import Screen
from drumgame.input.events import HitEvent
from drumgame.input.keyboard_in import KeyboardInput

BPM = 90.0  # slow enough that a beat is 667 ms, far wider than the pairing window
WARMUP_BEATS = 4  # clicks after the count-in whose hits are not counted
COUNTED_BEATS = 32
END_PAD_S = 0.8
PULSE_S = 0.28  # how long the circle takes to fade after a click
LIVE_AFTER = 4  # hits before the running reading appears


class CalibrateScreen(Screen):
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
        self.measuring_screen = False  # the silent second pass
        self.sound_result: Calibration | None = None  # kept while it runs
        self.visual_offset_ms: int | None = None  # set when that pass is saved
        super().__init__(screen, config)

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
            if self.measuring_screen:
                self.audio.stop()
            else:
                self.audio.play()
        self.clock.start(-self.lead_in)

    def run(self, max_seconds: float | None = None) -> tuple[Calibration | None, bool]:
        """Run until the player leaves. Returns the sound result (None if that
        pass never finished) and whether they chose to keep it. The screen
        pass, if saved, is in `visual_offset_ms`."""
        frame_clock = pygame.time.Clock()
        started = time.perf_counter()
        self.start()
        running = True
        while running:
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    running = False
                elif self.system_event(event):
                    pass
                elif event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                    running = False
                elif event.type == pygame.KEYDOWN and event.key == pygame.K_RETURN:
                    if self.result is not None and self.result.reliable:
                        self._keep()
                        running = False
                elif event.type == pygame.KEYDOWN and event.key == pygame.K_v:
                    self.measure_screen()
                elif event.type == pygame.KEYDOWN and event.key == pygame.K_r:
                    self.start()
                elif event.type == pygame.MOUSEBUTTONDOWN and (
                    event.button == 3 or (event.button == 1 and self.hover(event) == "back")
                ):
                    running = False
                else:
                    self.keyboard.handle_event(event)

            if self.audio is not None and not self.measuring_screen:
                for song_time, perf_time in self.audio.drain_observations():
                    self.clock.observe(song_time, perf_time)
            now = self.clock.now()
            self._drain_hits(finished=self.result is not None)
            if self.result is None and now >= self.end_time:
                self.result = analyze(self.click_times, self.hit_times, self.first_counted)

            self.draw(now)
            self.present()
            frame_clock.tick(self.config.fps)
            if max_seconds is not None and time.perf_counter() - started >= max_seconds:
                running = False
        if self.audio is not None:
            self.audio.stop()
        return self.sound_result or self.result, self.accepted

    def measure_screen(self) -> None:
        """Keep the sound result and go on to the silent pass."""
        if self.measuring_screen or self.result is None or not self.result.reliable:
            return
        self._keep()
        self.sound_result = self.result
        self.measuring_screen = True
        self.start()

    def _keep(self) -> None:
        """Accept the finished pass."""
        assert self.result is not None
        if self.measuring_screen:
            self.visual_offset_ms = round(self.result.median_ms)  # late hits: draw earlier
        else:
            self.accepted = True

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

    def arrange(self) -> None:
        self.backdrop = theme.Backdrop(self.screen.get_size(), calm=True)

    def _hints(self) -> str:
        leave = "Esc keep the sound result only" if self.measuring_screen else None
        if self.result is None:
            return f"R restart    {leave or 'Esc quit without saving'}"
        if not self.result.reliable:
            return f"R try again    {leave or 'Esc quit'}"
        if self.measuring_screen:
            return f"Enter save    R try again    {leave}"
        return "Enter save    V save, then check the screen    R try again    Esc quit"

    def draw(self, now: float) -> None:
        screen, text, px = self.screen, self.text, self.text.px
        w, h = screen.get_size()
        self.zones.clear()
        self.backdrop.draw(screen, 0.0)  # still: the click is what to follow
        plate, content = chrome.screen_frame(screen, text, "CALIBRATE", self._hints(),
                                             (self.midi_status, self.midi_connected),
                                             always=True)  # fmt: skip
        self.zones.add(plate, "back")
        ask = "Hit any pad on every click. Stay with the sound."
        if self.measuring_screen:
            ask = "No sound now. Hit any pad as each note reaches the line."
        words = text.fit(ask, ui.BODY, content.width - px(80))
        tip = pygame.Rect(0, content.top, text.width(words, ui.BODY) + px(60), px(48))
        tip.centerx = w // 2
        art.plate(screen, tip, text.scale, alpha=0.9)
        text.draw(screen, words, ui.BODY, tip.center, ui.TEXT, "center")

        below = px(150)  # the reading under the disc
        d = max(px(120), min(px(250), content.bottom - tip.bottom - below - px(24)))
        center = (w // 2, tip.bottom + px(14) + d // 2)
        if not self.measuring_screen:
            self._draw_pulse(now, center, d)
        elif self.result is None:
            self._draw_fall(now, center, d)
        panel = pygame.Rect(0, center[1] + d // 2 + px(12), min(px(720), content.width), px(118))
        panel.centerx = w // 2
        panel.bottom = min(panel.bottom, content.bottom)
        inner = art.panel(screen, panel, text.scale, accent=art.GOLD)
        if self.result is None:
            self._draw_progress(now, center, inner)
        else:
            self._draw_result(self.result, center, inner)
        warning = ""
        if self.audio is None and not self.measuring_screen:
            warning = "No audio device found: there is no click to follow"
        elif not self.midi_connected:
            warning = "Keyboard hits are timed once per frame: calibrate on the kit"
        if warning:
            chrome.message(screen, text, warning, (w // 2, h - px(64)), content.width,
                           anchor="midbottom")  # fmt: skip

    def _draw_pulse(self, now: float, center: tuple[int, int], d: int) -> None:
        """A cymbal that flashes on every click."""
        i = bisect_right(self.click_times, now) - 1
        k = 0.0
        if i >= 0 and self.result is None:
            k = 1.0 - ui.ease_out((now - self.click_times[i]) / PULSE_S)
        rim = art.medal_surface(d, art.STEEL, round(self.text.scale, 3))
        self.screen.blit(rim, rim.get_rect(center=center))
        head = round(d * 0.32)
        pygame.draw.circle(self.screen, ui.mix(ui.LANE_BASE, theme.CYAN, 0.85 * k), center, head)
        if k > 0:
            glow = art.glow_surface(d, theme.CYAN, 1.0)
            glow.set_alpha(round(255 * k))
            self.screen.blit(glow, glow.get_rect(center=center))
        pygame.draw.circle(self.screen, art.shade(theme.CYAN, -0.3), center, head,
                           max(1, self.text.px(3)))  # fmt: skip

    def _draw_fall(self, now: float, center: tuple[int, int], d: int) -> None:
        """Notes falling to a line, at the speed they fall in a song."""
        px = self.text.px
        lane = pygame.Rect(0, 0, px(220), d)
        lane.center = center
        pygame.draw.rect(self.screen, ui.LANE_BASE, lane)
        line = lane.bottom - px(36)
        pygame.draw.rect(self.screen, ui.HIT_LINE, (lane.left, line - px(2), lane.width, px(5)))
        speed = (line - lane.top) / self.config.scroll_seconds  # pixels per second
        clip = self.screen.get_clip()
        self.screen.set_clip(lane)
        for t in self.click_times:
            note = pygame.Rect(0, 0, lane.width - px(24), px(14))
            note.center = (lane.centerx, round(line - (t - now) * speed))
            if note.colliderect(lane):
                pygame.draw.rect(self.screen, theme.CYAN, note, border_radius=px(4))
        self.screen.set_clip(clip)

    def _big(self, words: str, center: tuple[int, int], size: int) -> None:
        ui.fancy(self.text, self.screen, words, size, (center[0], center[1] + self.text.px(4)),
                 anchor="center", tabular=True)  # fmt: skip

    def _draw_progress(self, now: float, center: tuple[int, int], inner: pygame.Rect) -> None:
        screen, text, px = self.screen, self.text, self.text.px
        if self.measuring_screen:
            center = (center[0] + px(250), center[1])
        if now < 0:
            counted = sum(1 for t in self.count_in if t <= now + 0.02)
            if counted:
                self._big(str(counted), center, ui.SCORE)
            else:
                self._big("READY", center, ui.TITLE)
        else:
            beat = min(int(now / self.beat_s) + 1, WARMUP_BEATS + COUNTED_BEATS)
            self._big(f"{beat}/{WARMUP_BEATS + COUNTED_BEATS}", center, ui.TITLE)
        live = self._live()
        cx = inner.centerx
        if live is None:
            msg = "Warming up" if now < self.first_counted else "Listening..."
            text.draw(
                screen, msg, ui.TITLE, (cx, inner.centery), ui.TEXT_DIM, "center", display=True
            )
        else:
            ms, n = live
            side = "late" if ms > 0 else "early"
            label = "On the beat" if abs(ms) < 5 else f"{abs(ms):.0f} ms {side} so far"
            text.draw(screen, label, ui.TITLE, (cx, inner.top + px(10)), anchor="midtop")
            text.draw(screen, f"{n} hits counted", ui.CAPTION, (cx, inner.top + px(56)),
                      ui.TEXT_DIM, "midtop")  # fmt: skip

    def _draw_result(self, r: Calibration, center: tuple[int, int], inner: pygame.Rect) -> None:
        screen, text, px = self.screen, self.text, self.text.px
        cx = inner.centerx
        if r.reliable:
            sign = "+" if r.offset_ms > 0 else ""
            value = f"{sign}{r.offset_ms}"
            label = "ms  suggested offset"
            if self.measuring_screen:
                value, label = f"{round(r.median_ms):+d}", "ms  suggested visual offset"
            self._big(value, center, ui.VALUE + 12)
            text.draw(screen, label, ui.BODY, (cx, inner.top + px(8)), ui.TEXT,
                      "midtop")  # fmt: skip
            side = "late" if r.median_ms > 0 else "early"
            if abs(r.median_ms) < 5:
                detail = "You were on the beat already."
            else:
                detail = f"You landed {abs(r.median_ms):.0f} ms {side} on average"
            detail += f" (spread {r.spread_ms:.0f} ms over {r.used} hits)"
            text.draw(screen, text.fit(detail, ui.CAPTION + 2, inner.width - px(24)),
                      ui.CAPTION + 2, (cx, inner.top + px(48)), ui.TEXT_DIM, "midtop")  # fmt: skip
        else:
            self._big("RETRY", center, ui.TITLE)
            text.draw(screen, "Try again", ui.TITLE, (cx, inner.top + px(8)), ui.WARN, "midtop",
                      display=True)  # fmt: skip
            text.draw(screen, text.fit(r.problem or "", ui.BODY, inner.width - px(24)), ui.BODY,
                      (cx, inner.top + px(54)), ui.TEXT, "midtop")  # fmt: skip
