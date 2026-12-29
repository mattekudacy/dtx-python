"""Recording a chart by playing."""

import queue
from datetime import datetime

import numpy as np
import pygame
import pytest

from drumgame import main, recorder
from drumgame.chart.model import Chart
from drumgame.config import load_config
from drumgame.game.display import open_display
from drumgame.game.screens.record import RecordScreen
from drumgame.input.events import HitEvent
from drumgame.input.keyboard_in import KeyboardInput
from drumgame.library import scan

WHEN = datetime(2026, 1, 2, 3, 4)


@pytest.fixture(autouse=True)
def headless(monkeypatch, tmp_path):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    pygame.init()
    yield
    pygame.quit()


def take(t, lane="snare", velocity=100):
    return recorder.Take(t, lane, velocity)


@pytest.mark.parametrize(
    ("t", "steps", "tick"),
    [
        (0.5, 4, 480),  # 120 BPM: half a second is a beat
        (0.53, 4, 480),  # a little late: onto the beat
        (-0.04, 4, 0),  # a little ahead of the first beat
        (-0.4, 4, None),  # a tap during the count-in
        (1 / 6, 3, 160),  # a triplet
        (0.53, 0, 509),  # snap off
    ],
)
def test_hits_snap_to_the_grid(t, steps, tick):
    assert recorder.tick_of(t, 120, steps) == tick


def test_a_double_is_one_note_and_soft_hits_are_ghosts():
    chart = recorder.to_chart(
        [take(0.0, velocity=20), take(0.01), take(0.5, velocity=20), take(0.0, "kick")],
        "x", 120, 4,
    )  # fmt: skip
    assert [(n.tick, n.lane, n.ghost) for n in chart.notes] == [
        (0, "kick", False), (0, "snare", False), (480, "snare", True),
    ]  # fmt: skip


def test_saved_recordings_are_listed_and_never_overwritten(tmp_path):
    backing = tmp_path / "song.MP3"
    backing.write_bytes(b"audio")
    first = recorder.save([take(0.0)], tmp_path / "songs", 100, 4, backing, WHEN)
    second = recorder.save([take(0.0)], tmp_path / "songs", 100, 4, None, WHEN)
    assert first.name == "Recording 2026-01-02 0304.json"
    assert second.name == "Recording 2026-01-02 0304 (2).json"
    chart = Chart.load(first)
    assert (first.parent / chart.audio.file).read_bytes() == b"audio"
    assert chart.tempos[0].bpm == 100
    assert {s.title for s in scan(tmp_path / "songs").songs} == {first.stem, second.stem}


def make(tmp_path, **kwargs):
    hits: queue.Queue = queue.Queue()
    screen = RecordScreen(
        open_display(1280, 720, False), load_config(), hits, KeyboardInput(hits, {}),
        "test", True, tmp_path / "songs", **kwargs,
    )  # fmt: skip
    return screen, hits


def test_set_up_record_and_save(tmp_path):
    screen, hits = make(tmp_path)
    screen.draw(0.0)
    screen.key(pygame.K_RIGHT, shift=True)  # tempo 110
    screen.key(pygame.K_DOWN)
    screen.key(pygame.K_RIGHT)  # snap: 1/16 triplets
    screen.key(pygame.K_DOWN)
    screen.key(pygame.K_LEFT)  # click off
    assert (screen.bpm, recorder.SNAPS[screen.snap][0], screen.click) == (
        110, "1/16 triplets", False,
    )  # fmt: skip
    screen.key(pygame.K_RETURN)
    assert screen.state == "recording"
    screen.draw(-1.0)
    at = screen.clock._anchor  # song time 0
    hits.put(HitEvent(lane="kick", velocity=100, time=at, source="midi"))
    screen._drain_hits()
    screen.draw(1.0)
    screen.key(pygame.K_RETURN)
    assert screen.state == "done" and screen.notes() == [(0, "kick")]
    screen.draw(0.0)
    screen.key(pygame.K_RETURN)
    assert screen.saved is not None and screen.saved.is_file()


def test_nothing_played_is_not_saved_and_escape_discards(tmp_path):
    screen, _ = make(tmp_path)
    screen.start()
    screen.key(pygame.K_RETURN)
    screen.key(pygame.K_RETURN)
    assert screen.saved is None and "Nothing" in screen.message
    screen.draw(0.0)
    screen.key(pygame.K_BACKSPACE)
    assert screen.state == "recording"
    screen.key(pygame.K_ESCAPE)
    assert screen.state == "setup"
    assert not screen.key(pygame.K_d)  # a drum key is left for the drums


def test_the_backing_track_and_click_reach_the_audio(tmp_path):
    loaded = []

    class Audio:
        sample_rate = 44100

        def load(self, program, lead_in_s, speed=1.0):
            loaded.append((len(program) / self.sample_rate, lead_in_s))

        def play(self, start_frame=0):
            pass

        def stop(self):
            pass

    music = np.zeros((44100 * 3, 2), dtype=np.int16)
    screen, _ = make(tmp_path, audio=Audio(), music=music, bpm=120)
    assert not screen.click and screen.length_s == pytest.approx(5.0)
    screen.start()
    ((length, lead_in),) = loaded
    assert lead_in == pytest.approx(2.0) and length == pytest.approx(5.0, abs=0.1)


def test_the_command_line_checks_the_audio_and_records(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(main, "open_audio", lambda config: None)
    assert main.main(["--record", "--backing", str(tmp_path / "none.mp3")]) == 2
    monkeypatch.setattr(RecordScreen, "run", lambda self, max_seconds=None: None)
    assert main.main(["--record", "--no-midi", "--songs", str(tmp_path / "s")]) == 0
    assert "nothing saved" in capsys.readouterr().out
