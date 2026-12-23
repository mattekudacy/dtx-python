"""The spoken difficulties: which clip a chart's label gets, and when it plays."""

import numpy as np
import pytest

from drumgame.game import voices
from drumgame.game.audio import AudioEngine
from drumgame.game.ui_sounds import UiSounds

RATE = 44100


@pytest.mark.parametrize(
    ("label", "index", "name"),
    [
        ("Basic", 0, "basic"), ("ADVANCED", 1, "advanced"), ("Extreme", 2, "extreme"),
        ("Master", 3, "master"), ("Easy", 2, "basic"), ("Normal", 0, "advanced"),
        ("Hard", 0, "extreme"), ("EXPERT", 0, "extreme"),
        ("xg_nov_d", 3, "basic"), ("mstr", 0, "master"), ("adv", 0, "advanced"),
        ("Level 1", 0, "basic"), ("???", 3, "master"),  # unknown: by its place
        ("No LoFi", 4, None), ("Mastery course", 5, None),
    ],
)  # fmt: skip
def test_labels_map_to_the_four_clips(label, index, name):
    assert voices.tier(label, index) == name


@pytest.mark.parametrize("name", voices.TIERS)
def test_every_clip_ships_and_starts_on_the_word(name):
    pcm = voices.trimmed(voices.load_voice(voices.voice_path(f"{name}.mp3"), RATE))
    assert 0.5 * RATE < len(pcm) < 2 * RATE
    assert np.abs(pcm[: int(RATE * 0.01)]).max() > 0.01 * 32767  # no silence first


def test_a_new_difficulty_cuts_off_the_last_and_leaves_the_music_alone(monkeypatch):
    clip = np.full((RATE, 2), 8000, dtype=np.int16)

    class Ready:
        pcm = clip

    monkeypatch.setattr(voices, "difficulty", lambda name: Ready())
    eng = AudioEngine(RATE, 512)
    sounds = UiSounds(eng, lambda: 50)  # the menu volume does not turn the voice down
    sounds.difficulty("Basic", 0)
    eng.render(512)
    sounds.difficulty("Master", 3)
    assert len(eng._voices) == 2
    eng.render(1024)  # the first has faded out by now
    assert len(eng._voices) == 1
    assert eng._voices[0][2] == 1.0 and not eng._voices[0][3]  # full level, no ducking
    assert np.abs(eng.render(512)).max() == 8000  # one voice, not two on top of each other


def test_an_unknown_difficulty_or_an_undecoded_clip_just_ticks(monkeypatch):
    class Loading:
        pcm = None

    monkeypatch.setattr(voices, "difficulty", lambda name: Loading())
    eng = AudioEngine(RATE, 512)
    sounds = UiSounds(eng, lambda: 100)
    played = []
    monkeypatch.setattr(eng, "play_sound", lambda name, gain: played.append(name))
    sounds.difficulty("Basic", 0)
    sounds.difficulty("No LoFi", 4)
    assert played == ["move", "move"]
    UiSounds(None).difficulty("Basic", 0)  # no audio device: nothing happens
