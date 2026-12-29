"""Timing regression: recorded MIDI is judged the same as when it was recorded."""

import importlib.util
import json
from pathlib import Path

import pygame
import pytest

from drumgame.chart.demo import rock_beat
from drumgame.chart.timing import chart_tempo_map, resolve_notes
from drumgame.config import load_config

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("midi_session", ROOT / "tools/midi_session.py")
assert _spec and _spec.loader
midi_session = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(midi_session)

RECORDED = sorted((ROOT / "tests/data/sessions").glob("*.json"))


@pytest.fixture(autouse=True)
def headless(monkeypatch, tmp_path):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    pygame.init()
    yield
    pygame.quit()


@pytest.mark.parametrize("path", RECORDED, ids=lambda p: p.stem)
def test_a_recorded_session_is_judged_as_it_was(path):
    recording = json.loads(path.read_text("utf-8"))
    found, expected = midi_session.judge(recording), recording["expected"]
    assert found["stats"] == expected["stats"]
    for i, ((result, delta), (was, was_delta)) in enumerate(
        zip(found["notes"], expected["notes"], strict=True)
    ):
        assert result == was, f"note {i}"
        assert delta == pytest.approx(was_delta, abs=0.2), f"note {i}"


def test_the_replay_maps_debounces_and_times_each_note():
    config = load_config()
    chart = rock_beat()
    notes = resolve_notes(chart.notes, chart_tempo_map(chart))
    note_for = {lane: note for note, lane in sorted(config.midi_map.items(), reverse=True)}
    first, second, third = notes[0], notes[1], notes[2]
    events = [
        [first.time + 0.010, note_for[first.lane], 90, 9],  # perfect
        [first.time + 0.020, note_for[first.lane], 40, 9],  # a double trigger: dropped
        [second.time + 0.070, note_for[second.lane], 90, 9],  # good
        [third.time - 0.005, 1, 90, 9],  # not mapped to any pad
    ]
    result = midi_session.judge({"settings": midi_session.settings_of(config), "events": events})
    assert result["notes"][:3] == [["perfect", 10.0], ["good", 70.0], ["miss", None]]
    stats = result["stats"]
    assert (stats["perfect"], stats["good"], stats["stray"]) == (1, 1, 0)
    assert stats["miss"] == stats["total"] - 2


def test_recording_saves_what_was_played(monkeypatch, tmp_path):
    """The recorder itself, with the playing done by code instead of a kit."""
    from drumgame import main
    from drumgame.game.screens.play import PlayScreen

    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    monkeypatch.setattr(main, "open_audio", lambda config: None)

    class Kit:
        listener = None
        port_name = "TD-17"

        def close(self):
            pass

    kit = Kit()
    real = main.Session

    def session_with_a_kit(config, args):
        session = real(config, main.build_parser().parse_args(["--no-midi"]))
        session.midi = kit
        return session

    monkeypatch.setattr(main, "Session", session_with_a_kit)

    def play(self, max_seconds=None):
        self.start()
        kit.listener(36, 100, 9, "kick", "hit")
        self.finished = True
        return self.judge.stats

    monkeypatch.setattr(PlayScreen, "run", play)
    out = tmp_path / "sessions" / "s.json"
    assert midi_session.record(out) == 0
    recording = json.loads(out.read_text("utf-8"))
    ((_t, note, velocity, channel),) = recording["events"]
    assert (note, velocity, channel) == (36, 100, 9)
    pygame.init()
    assert midi_session.judge(recording) == recording["expected"]
