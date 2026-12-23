"""A chart's own drum sounds and extra tracks, and when the stage is cleared."""

from __future__ import annotations

import os
import queue
import wave

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import numpy as np
import pygame
import pytest

from drumgame.chart.importers.dtx import import_dtx
from drumgame.chart.model import Chart, TimedNote
from drumgame.config import load_config
from drumgame.game.audio import mix_layers
from drumgame.game.kit import Kit, load_kit
from drumgame.game.screens.play import END_PAD_S, PlayScreen, audible_seconds
from drumgame.input.events import HitEvent
from drumgame.input.keyboard_in import KeyboardInput
from drumgame.main import load_backing_track, load_chart_kit

RATE = 8000


def wav(path, frames: int, level: int = 1000):
    with wave.open(str(path), "wb") as f:
        f.setnchannels(2)
        f.setsampwidth(2)
        f.setframerate(RATE)
        f.writeframes(np.full((frames, 2), level, np.int16).tobytes())


@pytest.fixture
def pack(tmp_path):
    wav(tmp_path / "snare.wav", 100)
    wav(tmp_path / "rim.wav", 200)
    wav(tmp_path / "long.wav", RATE * 20)
    wav(tmp_path / "song.wav", RATE)
    wav(tmp_path / "drums.wav", 200_000, 500)  # big enough to be a track
    (tmp_path / "bad.xa").write_bytes(b"KWD1 not audio")
    path = tmp_path / "a.dtx"
    path.write_text(
        "#BPM: 120\n#WAV01: song.wav\n#WAV02: snare.wav\n#WAV03: rim.wav\n#WAV04: bad.xa\n"
        "#WAV05: long.wav\n#WAV06: drums.wav\n#VOLUME03: 50\n#PAN03: -100\n#VOLUME06: 50\n"
        "#00001: 01\n#00062: 06\n#00012: 0203\n#00013: 04\n#00016: 05\n"
    )
    return path


def test_the_chart_names_a_sample_for_each_note(pack):
    chart = import_dtx(pack).chart
    assert {(n.lane, n.sample) for n in chart.notes} >= {("snare", "02"), ("snare", "03")}
    assert chart.samples["03"].volume == 50 and chart.samples["03"].pan == -100
    assert Chart.from_dict(chart.to_dict()) == chart


def test_the_kit_keeps_what_can_be_played(pack):
    chart = import_dtx(pack).chart
    kit = load_kit(chart, pack.parent, RATE)
    assert sorted(kit) == ["02", "03"]  # the .xa cannot be read, the long one is no hit
    assert kit["03"][0].tolist() == [500, 0]  # half as loud, all to the left
    config = load_config()
    config.hit_sounds = "keyboard"
    assert load_chart_kit(chart, str(pack), config)
    config.drum_kit = "built-in"
    assert load_chart_kit(chart, str(pack), config) is None
    assert load_chart_kit(chart, None, load_config()) is None


def test_a_hit_takes_the_sound_of_the_nearest_note():
    a, b = np.zeros((1, 2), np.int16), np.ones((1, 2), np.int16)
    notes = [TimedNote(1.0, "snare", sample="a"), TimedNote(2.0, "snare", sample="b")]
    kit = Kit({"a": a, "b": b}, notes)
    for at, want in ((0.0, a), (1.4, a), (1.6, b), (9.0, b)):
        assert kit.sound("snare", at) is want
    assert kit.sound("kick", 1.0) is None


def test_a_second_track_is_mixed_into_the_song(pack):
    chart = import_dtx(pack).chart
    assert [(a.file, a.volume) for a in chart.layers] == [("drums.wav", 50)]
    music = load_backing_track(chart, str(pack), RATE)
    assert len(music) == 200_000
    assert music[0, 0] == 1250 and music[RATE + 1, 0] == 250


def test_mixing_places_clips_and_cuts_what_is_too_early():
    base = np.full((10, 2), 30000, np.int16)
    out = mix_layers(base, [(np.full((4, 2), 30000, np.int16), -2 / 10, 1.0)], 10)
    assert out[:3, 0].tolist() == [32767, 32767, 30000]
    assert mix_layers(base, [], 10) is base


def screen_for(pack, music=None, kit=None):
    pygame.init()
    hits: queue.Queue = queue.Queue()
    return PlayScreen(
        pygame.display.set_mode((800, 450)), import_dtx(pack).chart, load_config(), hits,
        KeyboardInput(hits, {}), "t", music=music, kit=kit,
    )  # fmt: skip


class Audio:
    sample_rate = RATE

    def __init__(self) -> None:
        self.played: list = []

    def play_sound(self, lane, gain=1.0):
        self.played.append(lane)

    def play_pcm(self, pcm, gain=1.0, duck=False, channel=None):
        self.played.append((len(pcm), channel))


def test_the_stage_clears_when_the_song_ends_not_at_the_last_note(pack):
    song = np.zeros((RATE * 60, 2), np.int16)
    song[: RATE * 30] = 2000  # then thirty silent seconds
    assert audible_seconds(song, RATE) == 30.0
    assert audible_seconds(np.zeros((5, 2), np.int16), RATE) == 0.0
    screen = screen_for(pack)
    assert screen.finish_time == screen.end_time == screen.last_note_time + END_PAD_S
    config = load_config()
    song = np.zeros((config.sample_rate * 40, 2), np.int16)
    song[: config.sample_rate * 30] = 2000
    assert screen_for(pack, music=song).finish_time == pytest.approx(30.0)
    pygame.quit()


def test_keys_play_the_charts_sounds(pack):
    chart = import_dtx(pack).chart
    screen = screen_for(pack, kit=load_kit(chart, pack.parent, RATE))
    screen.start()
    screen.audio = audio = Audio()
    for lane in ("snare", "kick"):
        screen._hit_sound(HitEvent(0.0, lane, 100, "keyboard"))
    assert audio.played == [(100, None), "kick"]  # no usable kick sample: the built-in one
    screen.config.drum_kit = "built-in"
    screen._hit_sound(HitEvent(0.0, "snare", 100, "keyboard"))
    assert audio.played[-1] == "snare"
    pygame.quit()
