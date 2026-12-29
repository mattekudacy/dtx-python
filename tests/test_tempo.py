"""Hearing the tempo of audio, on drum patterns built to a known one."""

import wave

import numpy as np
import pytest

from drumgame import main, recorder
from drumgame.chart.model import Chart
from drumgame.tempo import detect

RATE = 22050


def drums(bpm, first, seconds=30):
    """Kick on beat 1 and 3, snare-like noise on 2 and 4, a quiet hat between."""
    rng = np.random.default_rng(1)
    out = np.zeros(int(seconds * RATE))

    def add(t, sound):
        at = int(t * RATE)
        if at < len(out):
            out[at : at + len(sound)] += sound[: len(out) - at]

    n = np.arange(int(0.08 * RATE))
    kick = 0.9 * np.sin(2 * np.pi * 60 * n / RATE) * np.exp(-n / 600)
    snare = 0.5 * rng.uniform(-1, 1, len(n)) * np.exp(-n / 300)
    hat = 0.12 * rng.uniform(-1, 1, len(n) // 3) * np.exp(-n[: len(n) // 3] / 100)
    beat = 60 / bpm
    for k in range(int((seconds - first) / beat)):
        add(first + k * beat, kick if k % 2 == 0 else snare)
        if k % 4 == 0:  # a bass note as the bar begins, as when the chord changes
            m = np.arange(int(0.4 * RATE))
            add(first + k * beat, 0.5 * np.sin(2 * np.pi * 45 * m / RATE) * np.exp(-m / 4000))
        add(first + (k + 0.5) * beat, hat)
    return (np.clip(out, -1, 1) * 32767).astype(np.int16)


@pytest.mark.parametrize(("bpm", "first"), [(90, 0.4), (120, 0.0), (137.5, 1.1), (150, 0.9)])
def test_the_tempo_and_the_beat_are_found(bpm, first):
    found = detect(drums(bpm, first), RATE)
    assert found.bpm == pytest.approx(bpm, abs=0.05)
    # Kick and snare alternate every two beats, so beat 3 can be taken for beat 1.
    half_bar = 2 * 60 / bpm
    off = (found.first_beat_s - first + half_bar / 2) % half_bar - half_bar / 2
    assert abs(off) < 0.02
    assert 0 <= found.first_beat_s < 2 * half_bar
    assert found.confidence > 0.2


def test_a_very_fast_tempo_reads_as_half():
    assert detect(drums(174, 0.25), RATE).bpm == pytest.approx(87, abs=0.05)


def test_stereo_is_heard_the_same():
    mono = drums(100, 0.3)
    assert detect(np.stack([mono, mono], axis=1), RATE).bpm == pytest.approx(100, abs=0.05)


@pytest.mark.parametrize(
    ("pcm", "reason"),
    [(np.zeros(RATE * 2, np.int16), "seconds"), (np.zeros(RATE * 20, np.int16), "nothing")],
)
def test_nothing_to_go_on(pcm, reason):
    with pytest.raises(ValueError, match=reason):
        detect(pcm, RATE)


@pytest.mark.parametrize(("first", "bpm"), [(0.0, 120), (0.5, 120), (3.1, 97)])
def test_the_backing_track_is_started_so_its_bar_lands_on_a_bar(first, bpm):
    start = recorder.audio_start(first, bpm)
    bar = 4 * 60 / bpm
    assert 0 <= start < bar
    assert (start + first) / bar == pytest.approx(round((start + first) / bar))


def test_a_recording_keeps_where_the_audio_starts(tmp_path):
    backing = tmp_path / "song.wav"
    backing.write_bytes(b"x")
    take = recorder.Take(0.0, "kick", 100)
    path = recorder.save([take], tmp_path, 120, 4, backing, audio_start_s=1.5)
    assert Chart.load(path).audio.offset_ms == pytest.approx(1500)


def test_the_command_line(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    path = tmp_path / "beat.wav"
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(drums(110, 0.2).tobytes())
    assert main.main(["--detect-tempo", str(path)]) == 0
    assert "110 BPM" in capsys.readouterr().out
    assert main.main(["--detect-tempo", str(tmp_path / "none.wav")]) == 2
