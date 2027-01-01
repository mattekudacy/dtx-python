import queue

import numpy as np
import pytest

from drumgame.song_offsets import LIMIT_MS, SongOffsets


def test_offsets_are_remembered_per_song(tmp_path):
    path = tmp_path / "offsets.json"
    offsets = SongOffsets(path)
    offsets.set(tmp_path / "a.dtx", 35)
    offsets.set(tmp_path / "b.dtx", 10 * LIMIT_MS)
    again = SongOffsets(path)
    assert again.get(tmp_path / "a.dtx") == 35
    assert again.get(tmp_path / "b.dtx") == LIMIT_MS
    assert again.get(tmp_path / "c.dtx") == 0
    again.set(tmp_path / "a.dtx", 0)
    assert "a.dtx" not in path.read_text()


def test_a_broken_file_is_ignored(tmp_path):
    (tmp_path / "offsets.json").write_text('{"x": "ten"')
    assert SongOffsets(tmp_path / "offsets.json").get(None) == 0


def test_a_disk_problem_loses_only_the_correction(tmp_path):
    (tmp_path / "file").touch()
    offsets = SongOffsets(tmp_path / "file" / "offsets.json")
    offsets.set(None, 5)
    assert offsets.get(None) == 5


@pytest.fixture
def make_screen(monkeypatch, tmp_path):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    import pygame

    from drumgame.chart.demo import rock_beat
    from drumgame.chart.model import AudioRef
    from drumgame.config import load_config
    from drumgame.game.audio import AudioEngine
    from drumgame.game.display import open_display
    from drumgame.game.screens.play import PlayScreen
    from drumgame.input.keyboard_in import KeyboardInput

    pygame.init()

    def build(music=True, **kwargs):
        from dataclasses import replace

        chart = rock_beat(bars=2, bpm=120)
        audio = pcm = None
        if music:
            chart = replace(chart, audio=AudioRef("song.ogg", 100.0))
            audio = AudioEngine(load_config().sample_rate)
            pcm = np.full((audio.sample_rate * 10, 2), 1000, dtype=np.int16)
        hits = queue.Queue()
        screen = PlayScreen(
            open_display(800, 450, False), chart, load_config(), hits,
            KeyboardInput(hits, {}), "t", False, audio, pcm, **kwargs,
        )  # fmt: skip
        return screen

    return build


def first_sound(screen):
    return int(np.flatnonzero(screen._program()[:, 0] == screen._program().max())[0])


def test_a_saved_correction_moves_the_music_from_the_start(make_screen):
    plain, moved = make_screen(), make_screen(song_offset_ms=200)
    assert moved.chart.audio.offset_ms == 300.0
    assert moved.finish_time == pytest.approx(plain.finish_time + 0.2)


def test_nudging_moves_the_music_in_place_and_saves(make_screen):
    saved = []
    screen = make_screen(save_song_offset=saved.append)
    screen.start()
    screen.audio._pos = 1234
    before = screen.audio.program
    screen.nudge_music(25)
    screen.nudge_music(-5)
    assert saved == [25, 20]
    assert screen.chart.audio.offset_ms == 120.0
    assert screen.audio._pos == 1234 and screen.audio.playing
    assert len(screen.audio.program) > len(before)
    assert screen.notice == "Music +20 ms"
    screen.draw(0.0, 0.0)


def test_the_keys_nudge(make_screen):
    import pygame

    screen = make_screen()
    screen.start()
    assert screen._practice_key(pygame.K_EQUALS)
    assert screen._practice_key(pygame.K_EQUALS)
    assert screen._practice_key(pygame.K_MINUS)
    assert screen.song_offset_ms == 5
    assert screen.offset_shift is None


def test_no_music_no_nudge(make_screen):
    saved = []
    screen = make_screen(music=False, save_song_offset=saved.append)
    screen.nudge_music(5)
    assert screen.song_offset_ms == 0 and not saved
    assert "no music" in screen.notice
