"""The spoken name over the menu music, music ducking, and the STAGE CLEAR window."""

import queue
import time

import numpy as np
import pytest

from drumgame.game import voices
from drumgame.game.audio import DUCK_LEVEL, AudioEngine
from drumgame.game.menu_music import MenuMusic

RATE = 44100


@pytest.fixture
def engine():
    miniaudio = pytest.importorskip("miniaudio")
    eng = AudioEngine(RATE, 1024)
    assert eng.open(backends=[miniaudio.Backend.NULL]), eng.error
    yield eng
    eng.close()


def loud(seconds, value=10000):
    return np.full((int(RATE * seconds), 2), value, dtype=np.int16)


# -- the engine ----------------------------------------------------------------------


def test_a_clip_plays_over_everything_and_finishes():
    eng = AudioEngine(RATE, 512)
    eng.play_pcm(loud(0.05, 5000), 1.0)
    out = eng.render(512)
    assert out[0, 0] == 5000 and len(eng._voices) == 1
    eng.render(4096)
    assert eng._voices == []


def test_empty_or_silent_requests_start_nothing():
    eng = AudioEngine(RATE, 512)
    eng.play_pcm(np.zeros((0, 2), dtype=np.int16), 1.0)
    eng.play_pcm(loud(0.1), 0.0)
    assert eng._voices == []


def test_the_music_dips_while_a_ducking_voice_speaks_and_comes_back():
    eng = AudioEngine(RATE, 512)
    eng.load(loud(10.0, 10000), 0.0)
    eng.play()
    assert eng.render(512)[-1, 0] == 10000  # no voice: full level
    eng.play_pcm(
        np.zeros((RATE, 2), dtype=np.int16), 1.0, duck=True
    )  # a silent voice: only the dip
    levels = [int(eng.render(512)[-1, 0]) for _ in range(40)]  # about 0.46 s
    assert levels[0] > levels[-1]  # it eases down, not a cut
    assert levels[-1] == pytest.approx(10000 * DUCK_LEVEL, rel=0.05)
    for _ in range(80):  # the voice ends after a second; then the release
        eng.render(512)
    for _ in range(200):
        out = eng.render(512)
    assert int(out[-1, 0]) == pytest.approx(10000, rel=0.02)  # back up


def test_a_voice_that_does_not_duck_leaves_the_music_alone():
    eng = AudioEngine(RATE, 512)
    eng.load(loud(10.0, 10000), 0.0)
    eng.play()
    eng.play_pcm(np.zeros((RATE, 2), dtype=np.int16), 1.0)
    for _ in range(20):
        out = eng.render(512)
    assert out[-1, 0] == 10000


# -- the clips ---------------------------------------------------------------------------


def test_levelling_brings_the_peak_to_the_target_and_keeps_silence_silent():
    quiet = (np.sin(np.arange(2000) / 5) * 3000).astype(np.int16).reshape(-1, 1).repeat(2, 1)
    out = voices.levelled(quiet)
    assert int(np.abs(out).max()) == pytest.approx(32767 * voices.PEAK, abs=2)
    silent = np.zeros((10, 2), dtype=np.int16)
    assert (voices.levelled(silent) == 0).all()


def test_the_bundled_clips_decode_and_are_short_speech():
    pytest.importorskip("miniaudio")
    for name in (voices.NAME, voices.STAGE_CLEAR):
        pcm = voices.load_voice(voices.voice_path(name), RATE)
        assert 1.5 * RATE < len(pcm) < 4 * RATE, name
        assert int(np.abs(pcm).max()) > 0.8 * 32767


def test_a_missing_clip_is_silence_not_an_error(tmp_path):
    assert len(voices.load_voice(str(tmp_path / "nope.mp3"), RATE)) == 0


def test_a_voice_loads_in_the_background_once():
    pytest.importorskip("miniaudio")
    v = voices.Voice(voices.voice_path(voices.NAME))
    v.start_loading(RATE)
    deadline = time.time() + 5
    while not v.ready and time.time() < deadline:
        time.sleep(0.02)
    assert v.ready and v.seconds > 1.5
    first = v.pcm
    v.start_loading(RATE)
    assert v.pcm is first
    assert voices.shared(voices.NAME) is voices.shared(voices.NAME)


# -- the name at start-up -------------------------------------------------------------------


def make_music(engine, tmp_path, volume=100):
    import wave

    track = tmp_path / "t.wav"
    with wave.open(str(track), "wb") as w:
        w.setnchannels(2), w.setsampwidth(2), w.setframerate(RATE)
        w.writeframes(loud(1.0, 9000).tobytes())
    m = MenuMusic()
    m.attach(engine, lambda: volume, str(track), voices.voice_path(voices.NAME))
    return m


def say(m):
    """Ask for the name until its clip has been decoded."""
    deadline = time.time() + 5
    while not m.announce() and time.time() < deadline:
        time.sleep(0.02)
    assert m.voice.ready


def test_the_name_is_spoken_once_when_asked_for_with_the_music_ducked(engine, tmp_path):
    pytest.importorskip("miniaudio")
    m = make_music(engine, tmp_path)
    m.prepare()
    for i in range(30):
        m.tick(i * 0.2)  # the menus are open: they never say it by themselves
    assert not any(v[3] for v in engine._voices)
    say(m)
    assert any(v[3] for v in engine._voices)  # spoken, and it ducks the music
    spoken = len(engine._voices)
    assert m.announce()
    assert len(engine._voices) <= spoken  # never again this run
    m.hush()
    assert not any(v[4] for v in engine._voices)  # fading out, off its channel


def test_no_voice_at_volume_zero_or_when_none_is_configured(engine, tmp_path):
    pytest.importorskip("miniaudio")
    m = make_music(engine, tmp_path, volume=0)
    m.prepare()
    assert m.announce() and m.start()  # nothing to wait for
    for i in range(30):
        m.tick(i * 0.2)
    assert engine._voices == [] and not engine.playing
    plain = MenuMusic()
    plain.attach(engine, lambda: 100, None)
    assert plain.announce()
    assert plain.voice is None and engine._voices == []


# -- the STAGE CLEAR window --------------------------------------------------------------------


@pytest.fixture
def make_screen(monkeypatch, tmp_path):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    import pygame

    from drumgame.chart.demo import rock_beat
    from drumgame.config import load_config
    from drumgame.game.display import open_display
    from drumgame.game.screens.play import PlayScreen
    from drumgame.input.keyboard_in import KeyboardInput

    pygame.display.init()
    pygame.font.init()

    def build(audio=None):
        hits = queue.Queue()
        screen = PlayScreen(open_display(800, 450, False), rock_beat(bars=2, bpm=240),
                            load_config(), hits, KeyboardInput(hits, {}), "t", False, audio)  # fmt: skip
        return screen, pygame

    yield build
    pygame.quit()


def test_the_window_opens_when_the_song_ends_and_the_score_follows(make_screen):
    from drumgame.game.screens.play import CLEAR_S

    screen, _ = make_screen()
    screen.start()
    assert not screen._clearing(10.0)  # still playing
    screen.finished = True
    screen._finish_wall = 10.0
    assert screen._clearing(10.0) and screen._clearing(10.0 + CLEAR_S - 0.1)
    assert not screen._clearing(10.0 + CLEAR_S + 0.1)  # then the results screen
    screen.finished = True
    screen._finish_wall = None  # set from outside (as old tests do): straight to the score
    assert not screen._clearing(10.0)


def test_the_window_is_drawn_first_then_the_results(make_screen):
    from drumgame.game.screens.play import CLEAR_S

    screen, _ = make_screen()
    screen.start()
    screen.finished = True
    screen._finish_wall = 10.0
    screen.draw(5.0, 11.0)
    window = screen.screen.copy()
    assert screen._report is None  # the score is not worked out until it is shown
    screen.draw(5.0, 10.0 + CLEAR_S + 1)
    assert screen._report is not None
    import pygame

    assert pygame.image.tobytes(window, "RGB") != pygame.image.tobytes(screen.screen, "RGB")


@pytest.mark.parametrize("kind", ["return", "space", "escape", "click", "right"])
def test_each_skip_input_ends_the_window_but_does_not_leave(make_screen, monkeypatch, kind):
    from drumgame.game.screens.play import CLEAR_S

    screen, pg = make_screen()
    monkeypatch.setattr(
        screen, "start", lambda: screen.clock.start(0.0)
    )  # run() would restart the song
    screen.finished = True
    screen._finish_wall = time.perf_counter()
    keys = {"return": pg.K_RETURN, "space": pg.K_SPACE, "escape": pg.K_ESCAPE}
    if kind in keys:
        pg.event.post(pg.event.Event(pg.KEYDOWN, key=keys[kind], unicode="", mod=0))
    else:
        pg.event.post(
            pg.event.Event(pg.MOUSEBUTTONDOWN, pos=(3, 3), button=3 if kind == "right" else 1)
        )
    began = time.perf_counter()
    screen.run(max_seconds=0.3)
    assert time.perf_counter() - began >= 0.25  # it carried on instead of leaving
    assert screen._finish_wall <= began - CLEAR_S + 0.5  # the window was cut short
    assert not screen._clearing(time.perf_counter())


def test_escape_after_the_window_leaves_as_before(make_screen, monkeypatch):
    screen, pg = make_screen()
    monkeypatch.setattr(screen, "start", lambda: screen.clock.start(0.0))
    screen.finished = True
    screen._finish_wall = None  # no window: the score screen
    pg.event.post(pg.event.Event(pg.KEYDOWN, key=pg.K_ESCAPE, unicode="", mod=0))
    began = time.perf_counter()
    screen.run(max_seconds=5)
    assert time.perf_counter() - began < 1.0


def test_finishing_the_song_plays_the_voice_and_restarting_clears_the_window(make_screen):
    miniaudio = pytest.importorskip("miniaudio")
    eng = AudioEngine(RATE, 1024)
    assert eng.open(backends=[miniaudio.Backend.NULL]), eng.error
    try:
        screen, _ = make_screen(eng)
        clip = voices.shared(voices.STAGE_CLEAR)
        clip.pcm = loud(0.5, 7000)  # stand-in for the decoded clip
        screen.start()
        before = len(eng._voices)
        screen._say_stage_clear()
        assert len(eng._voices) == before + 1 and eng._voices[-1][3]  # over the results music
        screen.finished = True
        screen._finish_wall = 5.0
        screen.start()
        assert screen._finish_wall is None and not screen.finished
    finally:
        voices._shared.clear()
        eng.close()


@pytest.mark.parametrize("size", [(1280, 720), (800, 450), (1920, 1080)])
@pytest.mark.parametrize("still", [False, True])
def test_the_window_draws_at_every_size_and_stage_of_its_entrance(make_screen, size, still):
    import pygame

    from drumgame.game import ui
    from drumgame.game.results_view import draw_stage_clear

    screen = pygame.display.set_mode(size)
    text = ui.Text(ui.fit_scale(*size, 1.0))
    for t in (0.0, 0.1, 0.5, 2.9):
        screen.fill((20, 30, 60))
        draw_stage_clear(screen, text, "A Long Song Title " * 8, t, still)
    assert screen.get_at((size[0] // 2, size[1] // 2)) != (20, 30, 60, 255)  # something is on top
