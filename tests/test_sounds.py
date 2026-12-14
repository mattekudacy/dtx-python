import numpy as np
import pytest

from drumgame import saved
from drumgame.config import load_config
from drumgame.game.audio import MAX_VOICES, AudioEngine, build_program
from drumgame.game.sounds import PEAK, SoundBank, synth
from drumgame.lanes import LANES
from drumgame.settings import Settings

RATE = 44100


@pytest.mark.parametrize("lane", LANES)
def test_every_lane_has_a_loud_bounded_decaying_sound(lane):
    s = synth(lane, RATE)
    assert s.dtype == np.int16 and s.ndim == 2 and s.shape[1] == 2
    assert 0.03 * RATE < len(s) <= RATE  # between 30 ms and a second
    peak = np.abs(s).max()
    assert 0.6 * PEAK * 32767 < peak <= PEAK * 32767 + 1  # normalised
    assert (s[:, 0] == s[:, 1]).all()
    tail = np.abs(s[-len(s) // 10 :]).max()
    assert tail < 0.2 * peak  # it has died away by the end


def test_sounds_are_deterministic_and_different_per_lane():
    assert (synth("snare", RATE) == synth("snare", RATE)).all()
    shapes = {lane: synth(lane, RATE) for lane in LANES}
    assert len({s.tobytes() for s in shapes.values()}) == len(LANES)
    assert len(shapes["crash_l"]) > len(shapes["hihat"]) > 0  # a crash rings, a hat does not
    with pytest.raises(KeyError):
        synth("cowbell", RATE)


def test_the_bank_makes_each_sound_once():
    bank = SoundBank(RATE)
    assert bank.get("kick") is bank.get("kick")
    with pytest.raises(KeyError):
        bank.get("cowbell")


# -- the engine ---------------------------------------------------------------------


def silent_engine():
    eng = AudioEngine(RATE, 512)
    eng.load(np.zeros((RATE, 2), dtype=np.int16), 0.0)
    return eng


def test_a_sound_plays_over_silence_even_when_the_program_is_not_playing():
    eng = silent_engine()
    assert not eng.playing and (eng.render(256) == 0).all()
    eng.play_sound("snare")
    out = eng.render(512)
    sound = synth("snare", RATE)
    assert (out == sound[:512]).all()  # the same samples, unscaled
    out = eng.render(512)
    assert (out == sound[512:1024]).all()  # and it carries on in the next buffer


def test_a_sound_finishes_and_is_dropped_and_gain_scales_it():
    eng = silent_engine()
    eng.play_sound("hihat", 0.5)
    sound = synth("hihat", RATE)
    out = eng.render(len(sound) + 300)
    assert np.abs(out[: len(sound)].astype(int) - (sound * 0.5).astype(int)).max() <= 1
    assert (out[len(sound) :] == 0).all()  # nothing past the end of the sound
    assert eng._voices == []
    assert (eng.render(256) == 0).all()
    eng.play_sound("snare", 0.0)  # silent: not even started
    assert eng._voices == []


def test_sounds_add_to_the_program_and_to_each_other_and_clip():
    eng = AudioEngine(RATE, 512)
    eng.load(np.full((RATE, 2), 30000, dtype=np.int16), 0.0)
    eng.play()
    eng.play_sound("kick")
    eng.play_sound("kick")
    out = eng.render(512)
    kick = synth("kick", RATE)[:512].astype(int)
    expected = np.clip(30000 + 2 * kick, -32768, 32767)
    assert out.dtype == np.int16 and (out.astype(int) == expected).all()
    assert out.max() == 32767  # summed past full scale and clipped, not wrapped


def test_too_many_voices_drop_the_oldest():
    eng = silent_engine()
    for _ in range(MAX_VOICES + 5):
        eng.play_sound("hihat")
    assert len(eng._voices) == MAX_VOICES


def test_playing_sounds_does_not_disturb_the_clock_observations():
    eng = silent_engine()
    eng.play()
    eng.play_sound("snare")
    eng.render(512)
    assert len(eng.drain_observations()) == 1


def test_build_program_gains_scale_music_and_click_separately():
    music = np.full((RATE // 2, 2), 10000, dtype=np.int16)
    clicks = [(0.1, False)]
    full = build_program(RATE, 0.0, clicks, music)
    quiet = build_program(RATE, 0.0, clicks, music, 0.0, 0.0, 0.5)
    only_music = build_program(RATE, 0.0, [], music, 0.0, 0.25)
    assert (only_music[: len(music)] == 2500).all()
    click_only = build_program(RATE, 0.0, clicks, None)
    half_click = np.abs(quiet[: len(music)].astype(int) - click_only[: len(music)] / 2).max()
    assert half_click <= 1  # music muted, click halved
    assert np.abs(quiet).max() < np.abs(full).max()
    muted = build_program(RATE, 0.0, clicks, music, 0.0, 0.0, 0.0)
    assert (muted == 0).all() and len(muted) == len(full)


# -- settings ------------------------------------------------------------------------


@pytest.fixture
def home(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    return tmp_path


def test_volumes_and_mode_default_save_load_and_ignore_nonsense(home):
    c = load_config()
    assert (c.music_volume, c.click_volume, c.hit_volume, c.hit_sounds) == (
        100,
        100,
        80,
        "keyboard",
    )
    saved.save_section("audio", {"music_volume": 40, "hit_volume": 0, "hit_sounds": "always"})
    c = load_config()
    assert (c.music_volume, c.click_volume, c.hit_volume, c.hit_sounds) == (40, 100, 0, "always")
    saved.save_section("audio", {"music_volume": 250, "click_volume": True, "hit_sounds": "loud"})
    c = load_config()
    assert c.music_volume == 100 and c.click_volume == 100 and c.hit_sounds == "keyboard"


def test_a_bad_config_file_value_is_an_error(home, tmp_path):
    bad = tmp_path / "bad.toml"
    bad.write_text("[audio]\nhit_volume = 101\n")
    with pytest.raises(ValueError):
        load_config(bad)
    bad.write_text('[audio]\nhit_sounds = "sometimes"\n')
    with pytest.raises(ValueError):
        load_config(bad)


def test_volume_steps_clamp_and_changes_are_reported(home):
    s = Settings.from_config(load_config())
    original = s.copy()
    s.step_volume("music_volume", -1)
    assert s.music_volume == 95
    s.step_volume("click_volume", -1, big=True)
    assert s.click_volume == 80
    for _ in range(30):
        s.step_volume("hit_volume", 1)
    assert s.hit_volume == 100
    for _ in range(30):
        s.step_volume("hit_volume", -1, big=True)
    assert s.hit_volume == 0
    s.step_hit_sounds(1)
    assert s.hit_sounds == "always"
    s.step_hit_sounds(1)
    s.step_hit_sounds(1)
    assert s.hit_sounds == "keyboard"  # wrapped
    s.step_hit_sounds(-1)
    assert s.hit_sounds == "off"
    assert s.changes(original) == {
        "audio": {"music_volume": 95, "click_volume": 80, "hit_volume": 0, "hit_sounds": "off"}
    }
    with pytest.raises(KeyError):
        s.step_volume("master", 1)


def test_calibrating_keeps_the_other_saved_audio_settings(home):
    saved.save_section("audio", {"music_volume": 30})
    saved.save_section("audio", {"offset_ms": -8})  # what calibration now does
    assert saved.load_saved()["audio"] == {"music_volume": 30, "offset_ms": -8}
    assert load_config().music_volume == 30 and load_config().audio_offset_s == -0.008
