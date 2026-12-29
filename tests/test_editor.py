"""The chart editor."""

import numpy as np
import pygame
import pytest

from drumgame import main
from drumgame.chart.model import AudioRef, Chart, Note, TempoEvent, VideoRef
from drumgame.config import load_config
from drumgame.editor import Editor, copy_path
from drumgame.game.audio import AudioEngine
from drumgame.game.display import open_display
from drumgame.game.screens.edit import EditScreen
from drumgame.lanes import LANES
from drumgame.library import scan


@pytest.fixture(autouse=True)
def headless(monkeypatch, tmp_path):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    pygame.init()
    yield
    pygame.quit()


def chart(**kwargs):
    return Chart(title="Song", notes=[Note(0, "kick", sample="k"), Note(485, "snare")], **kwargs)


def test_notes_go_on_and_off_and_history_runs_both_ways():
    ed = Editor(chart())
    assert not ed.changed
    assert ed.toggle(960, "kick", 120)
    assert ed.notes[960, "kick"].sample == "k"  # sounds like its neighbour
    assert not ed.toggle(480, "snare", 120)  # the note just off the grid
    assert set(ed.notes) == {(0, "kick"), (960, "kick")}
    ed.ghost(0, "kick", 120)
    ed.ghost(240, "hihat", 120)
    assert ed.notes[0, "kick"].ghost and ed.notes[240, "hihat"].ghost
    while ed.undo():
        pass
    assert not ed.changed and (485, "snare") in ed.notes
    assert ed.redo() and (960, "kick") in ed.notes


def test_tempo_and_audio_move_together():
    base = chart(
        audio=AudioRef("a.ogg", 100.0), layers=[AudioRef("b.ogg", 300.0, 50)],
        video=VideoRef("v.mp4", 50.0), tempos=[TempoEvent(0, 100), TempoEvent(1920, 150)],
    )  # fmt: skip
    ed = Editor(base)
    ed.change_bpm(2000, 1)
    ed.change_bpm(0, -0.1)
    assert [t.bpm for t in ed.tempos] == [99.9, 151]
    assert ed.shift_audio(-10) and ed.offset_ms == 90
    out = ed.chart()
    assert (out.audio.offset_ms, out.layers[0].offset_ms, out.video.offset_ms) == (90, 290, 40)
    assert base.audio.offset_ms == 100 and base.tempos[0].bpm == 100
    assert not Editor(chart()).shift_audio(10)


def test_the_copy_goes_beside_the_original_and_never_over_it(tmp_path):
    source = tmp_path / "mstr.dtx"
    path = copy_path(source, "A: Song", tmp_path)
    assert path == tmp_path / "A_ Song (edited).json"
    path.write_text("{}")
    assert copy_path(source, "A: Song", tmp_path).name == "A_ Song (edited 2).json"
    assert copy_path(path, "A: Song (edited)", tmp_path) == path  # editing the copy again
    assert copy_path(None, "Rock Beat", tmp_path).parent == tmp_path / "Edited"


def test_bars_reach_past_the_notes_and_the_audio():
    bars = Editor(chart()).bars(30.0)
    assert bars[0] == (0, 1920) and bars[-1][1] > 30 * 960


def make(tmp_path, **kwargs):
    kwargs.setdefault("audio", None)
    return EditScreen(
        open_display(1280, 720, False), load_config(), Editor(kwargs.pop("chart", chart())),
        None, tmp_path / "songs", **kwargs,
    )  # fmt: skip


def test_keys_edit_and_save(tmp_path):
    screen = make(tmp_path)
    screen.draw()
    assert LANES[screen.lane] == "snare"
    screen.key(pygame.K_RIGHT)
    screen.key(pygame.K_RETURN)
    assert (120, "snare") in screen.editor.notes
    screen.key(pygame.K_g)
    assert screen.editor.notes[120, "snare"].ghost
    screen.key(pygame.K_z, pygame.KMOD_CTRL)
    screen.key(pygame.K_y, pygame.KMOD_CTRL)
    screen.key(pygame.K_ESCAPE)
    assert not screen.done and "Not saved" in screen.message
    screen.key(pygame.K_s, pygame.KMOD_CTRL)
    assert screen.saved.name == "Song (edited).json"
    assert (120, "snare") in {(n.tick, n.lane) for n in Chart.load(screen.saved).notes}
    assert [s.title for s in scan(tmp_path / "songs").songs] == ["Song (edited)"]
    screen.key(pygame.K_s, pygame.KMOD_CTRL)  # the same file again
    assert len(list((tmp_path / "songs" / "Edited").iterdir())) == 1
    screen.key(pygame.K_ESCAPE)
    assert screen.done


def test_moving_snapping_and_the_mouse(tmp_path):
    screen = make(tmp_path)
    screen.key(pygame.K_LEFT)
    assert screen.tick == 0
    for _ in range(16):
        screen.key(pygame.K_RIGHT)
    assert screen.tick == 1920  # into the next bar
    screen.key(pygame.K_LEFT)
    assert screen.tick == 1800
    screen.key(pygame.K_s)  # sixteenth triplets
    assert screen.tick % screen.step == 0
    screen.key(pygame.K_PAGEDOWN)
    assert screen.bar_of(screen.tick) == 1
    screen.key(pygame.K_HOME)
    screen.key(pygame.K_END)
    assert screen.bar_of(screen.tick) == 0
    screen.draw()
    cell = screen.zones.find(("cell", LANES.index("ride"), 0))
    screen.handle(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=cell.center))
    assert (0, "ride") in screen.editor.notes
    screen.handle(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=3, pos=cell.center))
    assert screen.editor.notes[0, "ride"].ghost
    screen.handle(pygame.event.Event(pygame.MOUSEWHEEL, y=-1))
    screen.key(pygame.K_MINUS)
    assert "no backing" in screen.message


class Audio(AudioEngine):
    """Keeps what it is given instead of playing it."""

    def load(self, program, lead_in_s, speed=1.0):
        assert lead_in_s == 0
        self.loaded = program

    def play(self, start_frame=0):
        self.frame = start_frame


def test_playing_sounds_the_song_and_the_notes(tmp_path):
    rate = 44100
    music = np.full((rate * 10, 2), 100, np.int16)
    audio = Audio(rate)
    sample = np.full((1000, 2), 5000, np.int16)
    screen = make(tmp_path, chart=chart(audio=AudioRef("a.ogg", 500.0)), audio=audio,
                  music=music, samples={"k": sample})  # fmt: skip
    screen.click = False
    screen.key(pygame.K_SPACE)
    program = audio.loaded
    assert screen.playing and audio.frame == 0
    assert program[10, 0] == 4000  # the kick, at hit volume; the song has not started
    assert program[round(5.0 * rate), 0] == 100  # the song, at music volume
    screen.draw()
    screen.key(pygame.K_RIGHTBRACKET)  # an edit while playing is heard
    screen.key(pygame.K_c)
    assert screen.playing
    screen.key(pygame.K_SPACE)
    assert not screen.playing

    screen.key(pygame.K_l)
    screen.key(pygame.K_PAGEDOWN)
    screen.key(pygame.K_PAGEDOWN)
    screen.key(pygame.K_SPACE)
    assert audio.frame == round(screen.span[0] * rate) > 0
    screen.clock.start(screen.span[1] + 0.1)
    screen.update()  # round again
    assert screen.playing and screen.clock.now() < screen.span[1]
    before = screen.span
    screen.key(pygame.K_PAGEDOWN)
    screen.key(pygame.K_PAGEDOWN)
    screen.update()  # the loop follows the cursor
    assert screen.span[0] > before[0]
    screen.key(pygame.K_l)
    screen.key(pygame.K_SPACE)
    screen.clock.start(screen.span[1] + 0.1)
    screen.update()
    assert not screen.playing


def test_the_command_line(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(main, "open_audio", lambda config: None)
    monkeypatch.setattr(EditScreen, "run", lambda self, max_seconds=None: None)
    path = tmp_path / "s.json"
    chart().save(path)
    assert main.main([str(path), "--edit", "--no-midi"]) == 0
    assert "nothing saved" in capsys.readouterr().out
    assert main.main([str(tmp_path / "none.json"), "--edit", "--no-midi"]) == 2


def test_audio_volume_is_kept(tmp_path):
    chart(audio=AudioRef("a.ogg", 0, 70)).save(tmp_path / "c.json")
    assert Chart.load(tmp_path / "c.json").audio.volume == 70
