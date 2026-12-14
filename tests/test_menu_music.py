"""The menu music: when it starts, when it steps aside, and the new select sound."""

import time
import wave

import numpy as np
import pytest

from drumgame import brand
from drumgame.game import menu_music
from drumgame.game.audio import AudioEngine
from drumgame.game.menu_music import DELAY_S, MenuMusic, fade_in
from drumgame.game.sounds import synth

RATE = 44100


@pytest.fixture
def track(tmp_path):
    path = tmp_path / "track.wav"
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2), w.setsampwidth(2), w.setframerate(RATE)
        tone = (np.sin(np.arange(RATE) / 8) * 12000).astype("<i2")
        w.writeframes(np.repeat(tone, 2).tobytes())  # one second, loud
    return str(path)


@pytest.fixture
def engine():
    miniaudio = pytest.importorskip("miniaudio")
    eng = AudioEngine(RATE, 1024)
    assert eng.open(backends=[miniaudio.Backend.NULL]), eng.error
    yield eng
    eng.close()


def make(engine, track, volume=100):
    m = MenuMusic()
    level = [volume]
    m.attach(engine, lambda: level[0], track)
    return m, level


def wait_decoded(m, now):
    """Tick until the track is decoded and playing (decoding is on a thread)."""
    deadline = time.time() + 5
    while time.time() < deadline:
        now += 0.05
        m.tick(now)
        if m.owns_audio() and m.audio.playing:
            return now
        time.sleep(0.01)
    raise AssertionError("the menu music never started")


def test_it_waits_half_a_second_of_quiet_before_starting(engine, track):
    m, _ = make(engine, track)
    m.tick(10.0)  # the menus open: quiet begins
    m.tick(10.0 + DELAY_S - 0.05)
    assert not engine.playing
    wait_decoded(m, 10.0 + DELAY_S)
    assert m.owns_audio()


def test_it_fades_in_and_follows_the_music_volume(engine, track):
    m, _ = make(engine, track, volume=100)
    m.tick(0.0)
    wait_decoded(m, 0.5)
    loud = np.abs(m._program.astype(np.int32)).max()
    assert m._program[0, 0] == 0  # begins from silence
    assert loud == pytest.approx(12000 * menu_music.LEVEL, rel=0.02)  # under the volume setting
    engine.stop()  # the first one is done
    quiet, _ = make(engine, track, volume=50)
    quiet.tick(0.0)
    wait_decoded(quiet, 0.5)
    assert np.abs(quiet._program.astype(np.int32)).max() == pytest.approx(loud / 2, rel=0.03)


def test_volume_zero_means_silence(engine, track):
    m, _ = make(engine, track, volume=0)
    for i in range(30):
        m.tick(i * 0.1)
    assert not engine.playing and m._program is None


def test_it_stays_out_while_a_screen_holds_it_or_something_else_plays(engine, track):
    m, _ = make(engine, track)
    m.hold = True
    for i in range(30):
        m.tick(i * 0.1)
    assert not engine.playing  # a preview is wanted: no music
    m.hold = False
    engine.load(np.zeros((RATE * 5, 2), dtype=np.int16), 0.0)
    engine.play()  # a song is playing
    for i in range(30):
        m.tick(10 + i * 0.1)
    assert not m.owns_audio() and engine.playing


def test_after_a_song_it_comes_back_after_the_delay(engine, track):
    m, _ = make(engine, track)
    now = wait_decoded(m, 0.0)
    engine.load(np.zeros((RATE * 5, 2), dtype=np.int16), 0.0)  # a song takes the engine...
    engine.play()
    m.tick(now + 1)
    assert not m.owns_audio()
    engine.stop()  # ...and ends
    m.tick(now + 2)  # the menu is quiet again: the clock starts
    m.tick(now + 2 + DELAY_S - 0.1)
    assert not engine.playing
    wait_decoded(m, now + 2 + DELAY_S)


def test_it_loops_at_the_end(engine, track):
    m, _ = make(engine, track)
    now = wait_decoded(m, 0.0)
    engine.play(len(m._program))  # jump to the end
    assert engine.at_end
    m.tick(now + 1)
    assert engine.playing and not engine.at_end  # started over


def test_a_missing_track_leaves_the_menus_quiet(engine, tmp_path):
    m, _ = make(engine, str(tmp_path / "nope.mp3"))
    for i in range(40):
        m.tick(i * 0.1)
        time.sleep(0.005)
    assert not engine.playing


def test_no_audio_device_is_fine():
    m = MenuMusic()
    m.tick(1.0)  # never attached
    assert not m.owns_audio()


def test_fade_in_ramps_the_start_and_leaves_the_rest():
    pcm = np.full((RATE * 2, 2), 1000, dtype=np.int16)
    out = fade_in(pcm, RATE, 1.0)
    assert out[0, 0] == 0 and out[RATE // 2, 0] == pytest.approx(500, abs=5)
    assert (out[RATE:] == 1000).all() and (pcm == 1000).all()  # the original is untouched


def test_the_bundled_track_exists_and_decodes():
    miniaudio = pytest.importorskip("miniaudio")
    assert miniaudio
    from drumgame.game.audio import load_music

    pcm = load_music(menu_music.track_path(), 22050)
    assert len(pcm) > 22050 * 60  # a real, minutes-long track


# -- the song list ------------------------------------------------------------------


def test_a_highlighted_preview_holds_the_music_and_a_song_without_one_keeps_it(
    monkeypatch, tmp_path, track
):
    miniaudio = pytest.importorskip("miniaudio")
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    from pathlib import Path

    import pygame

    from drumgame.config import load_config
    from drumgame.game.display import open_display
    from drumgame.game.screens.menu import PREVIEW_DELAY_S, MenuScreen
    from drumgame.library import ChartEntry, SongEntry
    from drumgame.scores import Scores

    pygame.display.init()
    pygame.font.init()

    def song(title, preview):
        return SongEntry(title, "A", (ChartEntry("E", Path(f"/x/{title}.dtx")),), Path("/x"), None,
                         preview, 120.0)  # fmt: skip

    eng = AudioEngine(RATE, 1024)
    assert eng.open(backends=[miniaudio.Backend.NULL]), eng.error
    saved_state = (menu_music.MUSIC.audio, menu_music.MUSIC.volume, menu_music.MUSIC.path)
    try:
        menu_music.MUSIC.attach(eng, lambda: 100, track)
        songs = [song("Quiet", None), song("Loud", track)]
        menu = MenuScreen(open_display(800, 450, False), load_config(), songs,
                          Scores(tmp_path / "s.json"), eng, "songs")  # fmt: skip
        quiet_i = next(i for i, x in enumerate(menu.songs) if x.title == "Quiet")
        loud_i = next(i for i, x in enumerate(menu.songs) if x.title == "Loud")
        menu.selected = quiet_i  # a song with no preview
        now = wait_decoded(menu_music.MUSIC, 0.0)
        menu._update_preview(now)
        assert not menu_music.MUSIC.hold and menu_music.MUSIC.owns_audio() and eng.playing
        menu.selected = (
            loud_i  # a song with a preview: the music is held, and carries on until it swaps
        )
        menu._update_preview(now + 1)
        assert menu_music.MUSIC.hold and menu_music.MUSIC.owns_audio()
        deadline = time.time() + 5
        t = now + 1 + PREVIEW_DELAY_S
        while menu_music.MUSIC.owns_audio() and time.time() < deadline:
            menu._update_preview(t)
            time.sleep(0.02)
        assert not menu_music.MUSIC.owns_audio() and eng.playing  # the preview took over
        menu.selected = quiet_i  # back to a song with no preview: the preview stops...
        menu._update_preview(t + 1)
        assert not eng.playing and not menu_music.MUSIC.hold  # ...and the music may return
    finally:
        menu_music.MUSIC.hold = False
        menu_music.MUSIC.audio = saved_state[0]
        menu_music.MUSIC.detach()
        eng.close()
        pygame.quit()


# -- the select sound and the name ---------------------------------------------------


def test_select_is_a_click_then_a_thump_then_a_ring():
    s = synth("select", RATE)[:, 0].astype(np.float64)
    early = np.abs(s[: int(RATE * 0.012)]).max()  # the latch
    assert early > 0.3 * 32767  # a sharp transient right at the start
    spectrum = np.abs(np.fft.rfft(s[: int(RATE * 0.1)]))
    freqs = np.fft.rfftfreq(int(RATE * 0.1), 1 / RATE)
    low = spectrum[(freqs > 50) & (freqs < 250)].sum()
    assert low > 0  # there is weight under it
    ring = np.abs(np.fft.rfft(s[int(RATE * 0.08) : int(RATE * 0.2)]))
    f = np.fft.rfftfreq(int(RATE * 0.12), 1 / RATE)
    assert 1200 < f[int(np.argmax(ring))] < 2100  # and a bright fifth rings on top


def test_the_game_is_called_drumfreaks_on_screen():
    assert brand.TITLE == "DrumFreaks"
    from drumgame.chart.demo import rock_beat

    assert rock_beat().artist == "DrumFreaks"
