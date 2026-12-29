"""Wait mode: the song stops on a note until it is played."""

import queue

import pygame
import pytest

from drumgame.chart.demo import rock_beat
from drumgame.config import load_config
from drumgame.game.clock import SongClock
from drumgame.game.display import open_display
from drumgame.game.judge import Judgement
from drumgame.game.report import build_report
from drumgame.game.screens.play import PlayScreen
from drumgame.input.events import HitEvent
from drumgame.input.keyboard_in import KeyboardInput


@pytest.fixture(autouse=True)
def headless(monkeypatch, tmp_path):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    pygame.init()
    yield
    pygame.quit()


class Time:
    now = 100.0

    def __call__(self):
        return self.now


def make(offset_s=0.0, wait=True):
    hits: queue.Queue = queue.Queue()
    screen = PlayScreen(
        open_display(1280, 720, False), rock_beat(), load_config(), hits,
        KeyboardInput(hits, {}), "test", True, wait=wait,
    )  # fmt: skip
    time = Time()
    screen.clock = SongClock(offset_s, time_fn=time)
    screen.start()
    return screen, time, hits


def at(screen, time, song_time):
    """Let the clock run on to `song_time` and check, as a frame does."""
    time.now += song_time - screen.clock.now()
    return screen._check_wait(screen.clock.now())


def count_out(screen, time):
    """Let the count back in run to its end."""
    time.now += 4 * screen._beat_s() + 0.001
    screen._check_count(time.now)


def first_chord(screen):
    due = screen.judge.notes[0].time
    return due, [n.lane for n in screen.judge.notes if abs(n.time - due) < 0.005]


def play(screen, hits, time, lane):
    hits.put(HitEvent(lane=lane, velocity=100, time=time.now, source="midi"))
    screen._drain_hits(time.now)


@pytest.mark.parametrize("offset", [0.0, -0.08, 0.08])
def test_it_stops_on_the_note_and_goes_on_when_all_of_it_is_played(offset):
    screen, time, hits = make(offset)
    due, lanes = first_chord(screen)
    assert at(screen, time, due + 0.09) == pytest.approx(due + 0.09)  # still in the window
    assert screen.holding is None
    assert at(screen, time, due + 0.2) == due
    time.now += 30.0
    assert screen.clock.now() == pytest.approx(due)
    assert not screen.paused
    assert screen.judge.update(screen.clock.now()) == []  # nothing is missed while it waits
    screen.draw(screen.clock.now(), time.now)

    assert len(lanes) > 1
    play(screen, hits, time, lanes[0])
    assert screen.holding == due  # the rest of the chord is still wanted
    for lane in lanes[1:]:
        play(screen, hits, time, lane)
    assert screen.holding == due  # counting back in first
    screen.draw(screen.clock.now(), time.now)
    time.now += 3 * screen._beat_s()
    screen._check_count(time.now)
    play(screen, hits, time, lanes[0])  # a warm-up tap is not judged
    assert screen.holding == due and screen.judge.stats.stray == 0
    screen.draw(screen.clock.now(), time.now)
    count_out(screen, time)
    assert screen.holding is None and screen.clock.running
    assert screen.clock.now() == pytest.approx(due)
    s = screen.judge.stats
    assert (s.good, s.miss, s.combo) == (len(lanes), 0, len(lanes))
    assert build_report(screen.judge, screen.bar_times).mean_ms is None  # no timing to report


def test_a_note_played_on_time_stops_nothing():
    screen, time, hits = make()
    due, lanes = first_chord(screen)
    time.now += due - screen.clock.now()
    for lane in lanes:
        play(screen, hits, time, lane)
    at(screen, time, due + 0.2)
    assert screen.holding is None
    assert screen.judge.results[0] is Judgement.PERFECT


def test_a_wrong_pad_is_a_stray_and_the_song_keeps_waiting():
    screen, time, hits = make()
    due, _ = first_chord(screen)
    at(screen, time, due + 0.2)
    play(screen, hits, time, "ride")
    assert screen.holding == due and screen.judge.stats.stray == 1


def test_it_can_be_paused_and_switched_off_while_waiting():
    screen, time, hits = make()
    due, lanes = first_chord(screen)
    at(screen, time, due + 0.2)
    screen.toggle_pause()
    assert screen.paused
    screen.draw(screen.clock.now(), time.now)
    play(screen, hits, time, lanes[0])
    assert screen.judge.stats.good == 0  # hits in the menu do not count
    screen.toggle_pause()
    assert screen.holding == due and not screen.paused  # back to waiting
    screen._practice_key(pygame.K_h)
    assert screen.holding is None and screen.clock.running
    screen.toggle_pause()
    assert screen.paused


def test_switched_off_from_the_pause_menu_it_goes_on_at_resume():
    screen, time, _hits = make()
    due, _ = first_chord(screen)
    at(screen, time, due + 0.2)
    screen.toggle_pause()
    screen._practice_key(pygame.K_h)
    assert screen.paused
    screen.toggle_pause()
    assert screen.holding is None and screen.clock.running


def test_pausing_during_the_count_starts_it_over():
    screen, time, hits = make()
    due, lanes = first_chord(screen)
    at(screen, time, due + 0.2)
    for lane in lanes:
        play(screen, hits, time, lane)
    screen.toggle_pause()
    time.now += 60.0
    screen._check_count(time.now)
    assert screen.paused and screen.holding == due
    screen.toggle_pause()
    assert not screen.paused and screen._count_from is not None
    screen._count_from = time.now  # toggle_pause stamps the real clock
    count_out(screen, time)
    assert screen.holding is None and screen.clock.running


def test_the_count_follows_the_tempo_and_the_practice_speed():
    screen, time, _hits = make()
    due, _ = first_chord(screen)
    at(screen, time, due + 0.2)
    assert screen._beat_s() == pytest.approx(0.6)  # 100 BPM
    screen.clock.rate = 0.5
    assert screen._beat_s() == pytest.approx(1.2)


def test_the_clicks_are_played_and_cut():
    played, cut = [], []

    class Audio:
        sample_rate = 44100

        def play_pcm(self, clip, gain=1.0, duck=False, channel=None):
            played.append((len(clip) / self.sample_rate, channel))

        def cut(self, channel):
            cut.append(channel)

        def pause(self):
            pass

    screen, time, _hits = make()
    due, _ = first_chord(screen)
    at(screen, time, due + 0.2)
    screen.audio = Audio()
    screen._start_count(time.now)
    assert played[0][1] == "count" and played[0][0] > 3 * 0.6
    screen._stop_count()
    assert cut == ["count"]


def test_restart_forgets_the_wait_and_h_switches_it_on():
    screen, time, _hits = make(wait=False)
    due, _ = first_chord(screen)
    assert not screen.practising
    at(screen, time, due + 0.2)
    assert screen.holding is None
    screen.start()
    screen._practice_key(pygame.K_h)
    assert screen.practising  # such a run sets no record
    at(screen, time, due + 0.2)
    screen.start()
    assert screen.holding is None and screen.clock.running


def test_a_loop_does_not_wrap_past_an_unplayed_note():
    screen, time, _hits = make()
    start, end = screen.practice.set_loop_bars(0, 0)
    screen.start()
    last = [i for i, n in enumerate(screen.judge.notes) if start <= n.time < end][-1]
    for i, n in enumerate(screen.judge.notes[:last]):
        if n.time < screen.judge.notes[last].time:
            screen.judge.waited_hit(i)
    now = at(screen, time, end + 0.001)
    assert screen.holding == screen.judge.notes[last].time == now
