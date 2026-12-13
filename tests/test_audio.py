import numpy as np
import pytest

from drumgame.game.audio import AudioEngine, build_program
from drumgame.game.clock import SongClock

RATE = 8000


def tone(seconds, value=1000):
    return np.full((int(seconds * RATE), 2), value, dtype=np.int16)


def test_music_lands_at_its_start_time():
    # 1 s of lead-in; the music starts at song time 0.5 s.
    prog = build_program(RATE, 1.0, music=tone(0.25), music_start_s=0.5)
    start = round(1.5 * RATE)
    assert prog[start - 1, 0] == 0 and prog[start, 0] == 1000
    assert prog[start + 2000 - 1, 0] == 1000 and len(prog) == start + 2000


def test_music_starting_before_the_buffer_is_trimmed_not_shifted():
    music = np.arange(RATE, dtype=np.int16).repeat(2).reshape(-1, 2)  # frame i has value i
    prog = build_program(RATE, 0.0, music=music, music_start_s=-0.25)  # first 0.25 s dropped
    assert prog[0, 0] == RATE // 4
    assert len(prog) == RATE - RATE // 4


def test_click_and_music_are_summed_and_clipped():
    prog = build_program(RATE, 0.0, [(0.0, True)], tone(1.0, 32000))
    assert prog.max() == 32767 and prog.dtype == np.int16  # click on top of loud music clips
    assert prog[RATE - 1, 0] == 32000  # music alone after the click has died


def test_empty_program():
    assert len(build_program(RATE, 2.0)) == 0


def make_engine(frames=1000):
    t = [100.0]
    eng = AudioEngine(RATE, 800, time_fn=lambda: t[0])
    eng.load(tone(10), lead_in_s=1.0)
    return eng, t


def test_render_copies_the_program_and_pads_past_the_end():
    eng = AudioEngine(RATE, 800)
    eng.load(tone(0.1), lead_in_s=0.0)  # 800 frames
    eng.play()
    out = eng.render(600)
    assert (out == 1000).all()
    out = eng.render(600)
    assert (out[:200] == 1000).all() and (out[200:] == 0).all()
    assert (eng.render(600) == 0).all()


def test_silent_until_played_and_while_paused():
    eng, _ = make_engine()
    assert (eng.render(256) == 0).all() and eng.drain_observations() == []
    eng.play()
    assert (eng.render(256) == 1000).all()
    eng.pause()
    assert (eng.render(256) == 0).all()
    eng.resume()
    eng.render(256)
    assert len(eng.drain_observations()) == 1  # pause threw the earlier one away


def test_observations_report_the_song_time_being_heard():
    eng, t = make_engine()
    eng.play()
    for _ in range(3):
        t[0] += 0.1
        eng.render(800)
    obs = eng.drain_observations()
    assert len(obs) == 3
    # buffer k starts at frame 800k; heard now is that minus the latency, minus the lead-in.
    for k, (song_time, perf) in enumerate(obs):
        assert song_time == pytest.approx(800 * k / RATE - 1.0 - 800 / RATE)
        assert perf == pytest.approx(100.1 * 1 + 0.1 * k)
    assert eng.drain_observations() == []


def test_engine_drives_the_clock_onto_the_sound_card_clock():
    """The card runs 0.02% fast against the CPU clock; the song clock must follow it."""
    perf = [50.0]
    eng = AudioEngine(RATE, 800, time_fn=lambda: perf[0])
    eng.load(tone(200), lead_in_s=0.0)
    clock = SongClock(time_fn=lambda: perf[0])
    eng.play()
    clock.start()
    card_per_cpu = 1.0002
    for _ in range(int(60 * RATE / 800)):
        perf[0] += 800 / RATE / card_per_cpu  # each buffer takes slightly less real time
        eng.render(800)
        for song_time, stamp in eng.drain_observations():
            clock.observe(song_time, stamp)
    # At the last callback's stamp the card plays what that buffer started at, less latency.
    played_by_card = (eng._pos - 800) / RATE - eng.latency_s
    assert clock.now() == pytest.approx(played_by_card, abs=0.002)


def test_real_device_on_the_null_backend():
    miniaudio = pytest.importorskip("miniaudio")
    eng = AudioEngine(44100, 1024)
    try:
        assert eng.open(backends=[miniaudio.Backend.NULL]), eng.error
        eng.load(np.full((44100, 2), 500, dtype=np.int16), 0.0)
        eng.play()
        import time

        deadline = time.time() + 3
        obs = []
        while time.time() < deadline and len(obs) < 5:
            obs += eng.drain_observations()
            time.sleep(0.02)
        assert len(obs) >= 5, "the device never asked for audio"
        song_times = [s for s, _ in obs]
        assert song_times == sorted(song_times)
    finally:
        eng.close()


def test_open_failure_is_reported_not_raised(monkeypatch):
    import miniaudio

    def boom(*a, **k):
        raise miniaudio.MiniaudioError("no device")

    monkeypatch.setattr(miniaudio, "PlaybackDevice", boom)
    eng = AudioEngine()
    assert eng.open() is False and "no device" in eng.error and not eng.is_open


def _write_wav(path, seconds, rate=22050, freq=440):
    import math
    import wave

    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(
            b"".join(
                int(8000 * math.sin(2 * math.pi * freq * i / rate)).to_bytes(
                    2, "little", signed=True
                )
                for i in range(int(seconds * rate))
            )
        )


def test_backing_track_end_to_end(monkeypatch, tmp_path):
    """A chart that names a wav: decode it, mix it, play it, and keep the clock on it."""
    miniaudio = pytest.importorskip("miniaudio")
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    import queue

    import pygame

    from drumgame.chart.demo import rock_beat
    from drumgame.chart.model import AudioRef
    from drumgame.config import load_config
    from drumgame.game.audio import load_music
    from drumgame.game.display import open_display
    from drumgame.game.screens.play import PlayScreen
    from drumgame.input.keyboard_in import KeyboardInput
    from drumgame.main import load_backing_track

    _write_wav(tmp_path / "song.wav", 2.0)
    chart = rock_beat(bars=1, bpm=240)
    chart.audio = AudioRef("song.wav", offset_ms=250)
    chart_file = str(tmp_path / "chart.json")

    # missing and undecodable files are warnings, not crashes
    assert load_backing_track(chart, str(tmp_path / "nowhere" / "c.json"), 44100) is None
    (tmp_path / "bad.wav").write_bytes(b"not audio")
    bad = rock_beat(bars=1)
    bad.audio = AudioRef("bad.wav")
    assert load_backing_track(bad, chart_file, 44100) is None
    assert load_backing_track(rock_beat(bars=1), chart_file, 44100) is None  # no audio in chart

    music = load_backing_track(chart, chart_file, 44100)
    assert music is not None and music.shape[1] == 2 and abs(len(music) / 44100 - 2.0) < 0.05
    assert music is not None and load_music(tmp_path / "song.wav", 44100).shape == music.shape

    pygame.display.init()
    pygame.font.init()
    eng = AudioEngine(44100, 1024)
    try:
        assert eng.open(backends=[miniaudio.Backend.NULL]), eng.error
        hits: queue.Queue = queue.Queue()
        cfg = load_config()
        screen = PlayScreen(
            open_display(640, 360, False), chart, cfg, hits, KeyboardInput(hits, {}),
            "test", False, eng, music,
        )  # fmt: skip
        assert screen.has_music
        # lead-in + 0.25 s offset + 2 s of music, and a count-in click before the music.
        assert len(eng._program) / 44100 == pytest.approx(screen.lead_in + 0.25 + 2.0, abs=0.01)
        first_music = round((screen.lead_in + 0.25) * 44100)
        assert eng._program[:first_music].any(), "count-in clicks missing"
        assert eng._program[first_music + 2000 : first_music + 3000].any(), "music missing"
        screen.run(max_seconds=1.0)
        assert eng._pos > 0, "the engine never played"
        assert abs(screen.clock.now() - (eng._pos / 44100 - screen.lead_in)) < 0.5
    finally:
        eng.close()
        pygame.quit()
