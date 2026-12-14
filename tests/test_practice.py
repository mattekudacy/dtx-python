import itertools

import numpy as np
import pytest

from drumgame.chart.model import TimedNote
from drumgame.game.audio import AudioEngine
from drumgame.game.clock import SongClock
from drumgame.game.judge import Judge, Judgement
from drumgame.game.practice import Practice
from drumgame.game.stretch import stretch

BARS = [0.0, 2.0, 4.0, 6.0, 8.0]  # four bars of two seconds


def test_speed_steps_clamp_and_wait_for_the_player_to_settle():
    p = Practice(BARS, 10.0)
    assert p.nudge_speed(-1, wall=0.0) == 0.95
    assert p.nudge_speed(-1, wall=0.2) == 0.90
    assert p.due_speed(0.5) is None  # still within the settle time of the last press
    assert p.due_speed(1.0) == 0.90 and p.pending is None
    for t in range(30):
        p.nudge_speed(-1, wall=10 + t * 0.01)
    assert p.pending == 0.5  # floor
    p.speed, p.pending = 1.0, None
    p.nudge_speed(+1, wall=20.0)
    assert p.pending == 1.0 and p.due_speed(21.0) is None  # same as now: nothing to do


def test_loop_marks_whole_bars():
    p = Practice(BARS, 10.0)
    assert p.mark_start(2.7) == 2.0  # in the second bar
    assert p.window is None  # no end yet
    assert p.mark_end(5.1) == 6.0  # the end of the third bar
    assert p.window == (2.0, 6.0)
    assert not p.wrap_due(5.99) and p.wrap_due(6.0)


def test_loop_end_of_the_last_bar_is_the_end_of_the_song():
    p = Practice(BARS, 10.5)
    p.mark_start(0.0)
    assert p.mark_end(9.0) == 10.5


def test_a_backwards_or_empty_loop_does_not_count():
    p = Practice(BARS, 10.0)
    p.mark_start(5.0)  # bar starting at 4
    p.mark_end(1.0)  # end of the first bar: before the start
    assert p.window is None and not p.wrap_due(99.0)
    p.mark_end(5.0)  # same bar: start 4, end 6
    assert p.window == (4.0, 6.0)


def test_marking_before_the_song_starts_uses_the_first_bar():
    p = Practice(BARS, 10.0)
    assert p.mark_start(-3.0) == 0.0


def test_clear_resets_the_loop_and_passes():
    p = Practice(BARS, 10.0)
    p.mark_start(0.0), p.mark_end(0.0)
    p.passes = 3
    p.clear_loop()
    assert p.window is None and p.passes == 0


def test_describe():
    p = Practice(BARS, 10.0)
    assert p.describe() == ""
    p.mark_start(2.5)
    assert p.describe() == "loop starts at bar 2"
    p.mark_end(4.5)
    assert p.describe() == "loop bars 2-3, pass 1"
    p.speed = 0.7
    p.pending = 0.6
    assert p.describe() == "70% -> 60%    loop bars 2-3, pass 1"
    p.pending = None
    p.clear_loop()
    assert p.describe() == "70% speed"


# -- the judge only counts notes inside the loop ------------------------------


def test_judge_window_ignores_notes_outside_and_restarts_cleanly():
    notes = [TimedNote(t, "snare") for t in (1.0, 3.0, 5.0, 7.0)]
    j = Judge(notes)
    j.restart((2.0, 6.0))
    assert j.stats.total == 2
    assert j.hit("snare", 1.0).judgement is Judgement.STRAY  # a hit on an outside note
    assert j.hit("snare", 3.02).judgement is Judgement.PERFECT
    j.update(20.0)
    assert (
        j.stats.miss == 1 and j.results[0] is None and j.results[3] is None
    )  # only note 5.0 missed
    assert j.finished
    j.restart()  # back to the whole song
    assert j.stats.total == 4 and j.stats.perfect == 0 and j.results == [None] * 4


# -- the clock at a different speed -------------------------------------------


class FakeTime:
    t = 100.0

    def __call__(self):
        return self.t


def test_clock_rate_runs_song_time_slower():
    ft = FakeTime()
    clock = SongClock(time_fn=ft, rate=0.5)
    clock.start(-2.0)
    assert clock.now() == pytest.approx(-2.0)
    ft.t += 10.0  # ten real seconds is five song seconds at half speed
    assert clock.now() == pytest.approx(3.0)
    assert clock.to_song_time(ft.t - 2.0) == pytest.approx(2.0)


def test_clock_rate_with_offset_and_audio_observation():
    ft = FakeTime()
    clock = SongClock(offset_s=0.040, time_fn=ft, rate=0.5)
    clock.start()
    # the card plays song time 4.0 at this moment; at half speed that took 8 real seconds
    clock.observe(4.0, ft.t + 8.0)
    ft.t += 8.0
    assert clock.now() == pytest.approx(
        4.0 + 0.040 * 0.5
    )  # latency is real time: half as much song


# -- the engine at a different speed ------------------------------------------


def test_engine_reports_song_time_at_the_stretched_speed_and_can_start_midway():
    t = [10.0]
    eng = AudioEngine(8000, 800, time_fn=lambda: t[0])
    eng.load(
        np.zeros((8000 * 20, 2), np.int16), lead_in_s=4.0, speed=0.5
    )  # 4 s of program = 2 s of song
    eng.play(start_frame=8000 * 10)  # 10 s into the program
    eng.render(800)
    ((song_time, _perf),) = eng.drain_observations()
    assert song_time == pytest.approx(
        (10.0 - 4.0 - 0.1) * 0.5
    )  # (program time - lead-in - latency) * speed


# -- stretching ---------------------------------------------------------------


def tone(freq, seconds, rate=22050):
    x = (12000 * np.sin(2 * np.pi * freq * np.arange(int(seconds * rate)) / rate)).astype(np.int16)
    return np.stack([x, x], axis=1)


def dominant_hz(pcm, rate=22050):
    spectrum = np.abs(np.fft.rfft(pcm[:, 0].astype(np.float64)))
    return np.fft.rfftfreq(len(pcm), 1 / rate)[spectrum.argmax()]


def test_stretch_changes_length_but_not_pitch():
    src = tone(440, 3.0)
    slow = stretch(src, 0.5)
    assert len(slow) == round(len(src) / 0.5)  # exactly, so the song cannot end off the notes
    assert dominant_hz(slow) == pytest.approx(440, abs=3)
    assert slow.dtype == np.int16 and slow.shape[1] == 2


def test_stretch_at_full_speed_is_the_same_audio_and_rejects_bad_speeds():
    src = tone(440, 0.5)
    assert stretch(src, 1.0) is src
    for bad in (0.1, 1.5):
        with pytest.raises(ValueError):
            stretch(src, bad)
    assert len(stretch(src[:0], 0.7)) == 0


@pytest.mark.parametrize("speed", [0.5, 0.55, 0.6, 0.65, 0.7, 0.75, 0.8, 0.85, 0.9, 0.95])
def test_hops_have_exactly_the_speed_as_their_ratio(speed):
    from drumgame.game.stretch import hops

    analysis, synthesis = hops(speed)
    assert analysis / synthesis == pytest.approx(speed, abs=1e-12)  # a rounded hop drifts
    assert 256 <= synthesis <= 1024


def test_stretched_events_stay_where_they_belong_from_start_to_end():
    """Noise bursts every half second: after stretching to 70%, the last burst must
    still be where the first one's spacing says, not a few hundred ms off."""
    rate = 22050
    rng = np.random.default_rng(2)
    x = np.zeros(rate * 40, np.float32)
    times = np.arange(1.0, 38.0, 0.5)
    n = int(0.03 * rate)
    for t in times:
        x[int(t * rate) : int(t * rate) + n] = rng.uniform(-1, 1, n) * np.hanning(n)
    pcm = np.repeat((x * 20000).astype(np.int16)[:, None], 2, axis=1)
    out = stretch(pcm, 0.7)
    env = np.convolve(np.abs(out[:, 0].astype(np.float32)), np.ones(40) / 40, mode="same")
    above = env > 600
    idx = np.flatnonzero(above[1:] & ~above[:-1]) + 1
    onsets = [idx[0]] + [i for a, i in itertools.pairwise(idx) if i - a > 0.1 * rate]
    found = np.array(onsets[: len(times)]) / rate
    assert len(onsets) == len(times)
    assert np.abs(found - times / 0.7).max() < 0.030  # 30 ms; it was 100+ with a rounded hop


# -- the play screen in practice mode -----------------------------------------


@pytest.fixture
def make_screen(monkeypatch, tmp_path):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    import queue

    import pygame

    from drumgame.chart.demo import rock_beat
    from drumgame.config import load_config
    from drumgame.game.display import open_display
    from drumgame.game.screens.play import PlayScreen
    from drumgame.input.keyboard_in import KeyboardInput

    pygame.display.init()
    pygame.font.init()
    engines = []

    def build(bars=8, bpm=240, music=None, speed=1.0, engine=False, keymap=None):
        audio = None
        if engine:
            import miniaudio

            audio = AudioEngine(44100, 1024)
            assert audio.open(backends=[miniaudio.Backend.NULL]), audio.error
            engines.append(audio)
        hits = queue.Queue()
        screen = PlayScreen(
            open_display(800, 450, False), rock_beat(bars=bars, bpm=bpm), load_config(), hits,
            KeyboardInput(hits, keymap or {}), "t", False, audio, music, None, speed,
        )  # fmt: skip
        return screen, pygame

    yield build
    for e in engines:
        e.close()
    pygame.quit()


def test_loop_wraps_back_to_its_start_and_only_counts_its_own_notes(make_screen):
    screen, _ = make_screen()
    screen.start()
    p = screen.practice
    p.mark_start(2.5)  # bpm 240: a bar is one second, so bar 3 is 2.0 to 3.0
    p.mark_end(3.5)  # ... and this ends bar 4, at 4.0
    assert p.window == (2.0, 4.0)
    in_loop = sum(2.0 <= n.time < 4.0 for n in screen.notes)
    screen.start()  # restarts straight into the loop, no count-in
    assert screen.clock.now() == pytest.approx(2.0, abs=0.05)
    assert screen.judge.stats.total == in_loop and in_loop > 0
    # time passes to the end of the loop: it wraps instead of carrying on
    screen.clock._anchor -= 2.1  # as if 2.1 s went by
    now = screen._check_practice(1.0, screen.clock.now())
    assert p.passes == 1 and now == pytest.approx(2.0, abs=0.05)
    assert screen.judge.stats.miss == 0  # restarted: nothing carried over


def test_backspace_restart_goes_to_the_loop_not_the_song_start(make_screen):
    screen, _ = make_screen()
    screen.practice.mark_start(2.5)
    screen.practice.mark_end(3.5)
    screen.start()
    assert screen.clock.now() >= 2.0 - 0.05
    screen.practice.clear_loop()
    screen.start()
    assert screen.clock.now() == pytest.approx(-screen.lead_in, abs=0.05)


def test_practice_keys_and_drum_keys_do_not_collide(make_screen):
    screen, pygame = make_screen(keymap={pygame_key: "kick" for pygame_key in (ord("1"),)})
    screen.start()
    p = screen.practice
    assert screen._practice_key(pygame.K_LEFTBRACKET) and p.pending == 0.95
    assert screen._practice_key(pygame.K_2) and p.loop_end is not None
    assert screen._practice_key(pygame.K_3) and p.loop_end is None
    assert not screen._practice_key(pygame.K_q)
    # in run(), a key that is mapped to a drum is handled as a drum hit first
    assert pygame.K_1 in screen.keyboard.keymap


def test_speed_change_without_music_is_immediate_and_scales_the_click(make_screen):
    screen, _ = make_screen(engine=True)
    screen.start()
    full = len(screen.audio._program)
    screen._change_speed(0.5)
    assert screen.practice.speed == 0.5 and screen.clock.rate == 0.5 and screen._prep is None
    tail = 44100 // 2  # the click track ends with a fixed half second of silence
    assert len(screen.audio._program) == (full - tail) * 2 + tail  # everything else twice as long
    assert screen.audio._speed == 0.5
    screen.clock._anchor -= 2.0  # two real seconds is one song second at half speed
    assert screen.clock.now() == pytest.approx(-screen.lead_in + 1.0, abs=0.1)


def test_speed_change_with_music_prepares_in_the_background_then_switches(make_screen):
    import time

    music = np.full((44100 * 6, 2), 800, dtype=np.int16)
    screen, _ = make_screen(music=music, engine=True)
    screen.start()
    screen._change_speed(0.8)
    assert screen._prep is not None and screen.clock.paused  # waiting, not playing
    deadline = time.time() + 20
    while screen._prep is not None and time.time() < deadline:
        screen._check_practice(time.perf_counter(), screen.clock.now())
        time.sleep(0.02)
    assert screen._prep is None and screen.practice.speed == 0.8
    assert screen.clock.running and not screen.clock.paused
    # the program is the stretched song: 6 s / 0.8 = 7.5 s of music plus the lead-in
    assert len(screen.audio._program) / 44100 >= 7.5
    assert 0.8 in screen._stretched
    # asking again for a speed already prepared needs no waiting
    screen._change_speed(0.8)
    assert screen._prep is None


def test_a_failed_stretch_keeps_the_old_speed_and_keeps_playing(make_screen, monkeypatch, capsys):
    import time

    import drumgame.game.screens.play as play

    def boom(*a, **k):
        raise RuntimeError("no memory")

    monkeypatch.setattr(play, "stretch", boom)
    screen, _ = make_screen(music=np.full((44100 * 2, 2), 500, dtype=np.int16), engine=True)
    screen.start()
    screen._change_speed(0.7)
    deadline = time.time() + 10
    while screen._prep is not None and time.time() < deadline:
        screen._check_practice(time.perf_counter(), screen.clock.now())
        time.sleep(0.02)
    assert screen.practice.speed == 1.0 and screen.clock.running
    assert "could not stretch" in capsys.readouterr().err


def test_gauge_failure_is_off_while_practising(make_screen):
    screen, _ = make_screen()
    assert not screen.practising
    screen.practice.speed = 0.8
    assert screen.practising
    screen.practice.speed = 1.0
    screen.practice.mark_start(0.0)
    screen.practice.mark_end(0.0)
    assert screen.practising


def test_practice_screen_draws_every_state(make_screen):
    screen, _pygame = make_screen(engine=True)
    screen.start()
    screen.draw(0.5, 0.0)
    screen.practice.nudge_speed(-1, 0.0)
    screen.practice.mark_start(1.0)
    screen.practice.mark_end(1.0)
    screen.draw(0.5, 0.0)  # the practice line in the panel
    screen.toggle_pause()
    screen.draw(0.5, 0.0)  # paused: the extra key hints
    import threading

    screen._prep = (0.7, threading.Thread(target=lambda: None))
    screen.draw(0.5, 0.0)  # preparing overlay


def test_starting_at_a_speed_from_the_command_line(make_screen):
    screen, _ = make_screen(engine=True, speed=0.75)
    assert screen.practice.speed == 0.75 and screen.clock.rate == 0.75
    assert screen.audio._speed == 0.75


def test_speed_argument_is_validated(capsys):
    from drumgame.main import main

    assert main(["--speed", "0.2"]) == 2
    assert main(["--speed", "1.5"]) == 2
    assert "--speed must be between" in capsys.readouterr().err


def test_the_trainer_key_toggles_it_and_the_status_line_says_so(make_screen):
    screen, pygame = make_screen()
    screen.start()
    assert screen.practice.trainer is None
    assert screen._practice_key(pygame.K_t) and screen.practice.trainer is not None
    assert "Speed trainer on" in screen.notice
    screen.draw(0.5, 0.0)
    assert screen._practice_key(pygame.K_t) and screen.practice.trainer is None
    assert screen.notice == ""


def finish_pass(screen, perfect_all=True):
    """End the current loop pass as if the player played it, clean or not."""
    s = screen.judge.stats
    s.perfect, s.good, s.miss, s.stray = (s.total, 0, 0, 0) if perfect_all else (0, 0, s.total, 0)
    screen.clock._anchor -= 10.0  # well past the end of the loop, whatever the speed
    return screen._check_practice(1.0, screen.clock.now())


def test_two_clean_loop_passes_raise_the_speed_and_a_miss_does_not_count(make_screen):
    screen, pygame = make_screen(speed=0.6)
    screen.start()
    p = screen.practice
    p.mark_start(2.5)
    p.mark_end(3.5)
    screen._practice_key(pygame.K_t)
    screen.start()
    finish_pass(screen)
    assert p.trainer.streak == 1 and p.speed == 0.6
    finish_pass(screen, perfect_all=False)  # a bad pass resets it
    assert p.trainer.streak == 0 and p.speed == 0.6
    finish_pass(screen)
    finish_pass(screen)
    assert p.speed == 0.65 and screen.clock.rate == 0.65 and p.passes == 4
    assert "65%" in screen.notice
    assert screen.clock.now() == pytest.approx(2.0, abs=0.05)  # back at the loop start


def test_the_trainer_does_nothing_without_a_loop_and_stops_at_full_speed(make_screen):
    screen, pygame = make_screen(speed=0.95)
    screen.start()
    screen._practice_key(pygame.K_t)
    screen.clock._anchor -= 99  # no loop: nothing wraps, the song just runs on
    assert screen.practice.window is None and not screen.practice.wrap_due(screen.clock.now())
    p = screen.practice
    p.mark_start(2.5)
    p.mark_end(3.5)
    screen.start()
    finish_pass(screen)
    finish_pass(screen)
    assert p.speed == 1.0
    finish_pass(screen)
    finish_pass(screen)
    assert p.speed == 1.0 and p.trainer.done and "Full speed" in screen.notice
    screen.draw(0.5, 0.0)


def test_a_trainer_speed_up_with_music_waits_for_the_stretch(make_screen):
    music = np.zeros((44100 * 10, 2), dtype=np.float32)
    screen, pygame = make_screen(speed=0.6, music=music, engine=True)
    screen.start()
    p = screen.practice
    p.mark_start(2.5)
    p.mark_end(3.5)
    screen._practice_key(pygame.K_t)
    screen.start()
    finish_pass(screen)
    finish_pass(screen)
    assert screen._prep is not None and screen.clock.paused  # stretching 65% in the background
    screen._prep[1].join(10)
    screen._check_practice(2.0, screen.clock.now())
    assert p.speed == 0.65 and screen._prep is None and not screen.clock.paused


def test_starting_with_weak_spots_loops_the_worst_one_and_w_moves_on(make_screen):
    screen, pygame = make_screen()
    screen.set_weak_spots([(2, 3), (5, 5)])
    assert screen.weak_spots == [(2, 3), (5, 5)]
    assert screen.practice.window == (2.0, 4.0)  # bpm 240: a bar is a second; bars 3-4
    screen._practice_key(pygame.K_w)
    assert screen.practice.window == (5.0, 6.0)
    assert screen.weak_spots == [(2, 3), (5, 5)]  # a copy: callers cannot change the screen's
    screen.weak_spots.clear()
    assert screen.weak_spots


@pytest.mark.parametrize(
    "mode, source, voices",
    [
        ("keyboard", "keyboard", 1),
        ("keyboard", "midi", 0),  # an e-kit already makes its own sound
        ("always", "midi", 1),
        ("always", "keyboard", 1),
        ("off", "keyboard", 0),
    ],
)
def test_hit_sounds_follow_the_mode_and_the_source(make_screen, mode, source, voices):
    from drumgame.input.events import HitEvent

    screen, _ = make_screen(engine=True)
    screen.start()
    screen.config.hit_sounds = mode
    screen.hits.put(HitEvent(0.0, "snare", 100, source))
    screen._drain_hits(0.0)
    assert len(screen.audio._voices) == voices


def test_hit_sounds_play_for_strays_while_paused_and_at_the_set_volume(make_screen):
    from drumgame.input.events import HitEvent

    screen, _ = make_screen(engine=True)
    screen.start()
    screen.toggle_pause()
    screen.config.hit_volume = 40
    screen.hits.put(HitEvent(0.0, "kick", 100, "keyboard"))
    screen._drain_hits(0.0)
    assert len(screen.audio._voices) == 1 and screen.audio._voices[0][2] == pytest.approx(0.4)
    screen.config.hit_volume = 0
    screen.hits.put(HitEvent(0.0, "kick", 100, "keyboard"))
    screen._drain_hits(0.0)
    assert len(screen.audio._voices) == 1  # volume 0 adds nothing


def test_no_audio_device_means_no_hit_sounds_and_no_crash(make_screen):
    from drumgame.input.events import HitEvent

    screen, _ = make_screen()  # no engine
    screen.start()
    screen.hits.put(HitEvent(0.0, "snare", 100, "keyboard"))
    screen._drain_hits(0.0)


def test_the_volume_settings_reach_the_program_the_screen_builds(make_screen):
    music = np.full((44100 * 3, 2), 10000, dtype=np.int16)
    screen, _ = make_screen(music=music, engine=True)
    screen.config.music_volume = 50
    screen._load_audio()
    program = screen.audio._program
    mid = program[len(program) // 2]
    assert abs(int(mid[0]) - 5000) <= 1
    screen.config.music_volume = 0
    screen._load_audio()
    program = screen.audio._program
    assert tuple(program[len(program) // 2]) == (0, 0)  # the song is muted


def test_right_click_pauses_and_a_second_one_resumes(make_screen):
    screen, pg = make_screen()
    pg.event.post(pg.event.Event(pg.MOUSEBUTTONDOWN, pos=(5, 5), button=3))
    screen.run(max_seconds=0.4)
    assert screen.clock.paused  # one right click pauses
    screen2, pg = make_screen()
    for _ in range(2):
        pg.event.post(pg.event.Event(pg.MOUSEBUTTONDOWN, pos=(5, 5), button=3))
    screen2.run(max_seconds=0.4)
    assert not screen2.clock.paused  # a second one resumes
