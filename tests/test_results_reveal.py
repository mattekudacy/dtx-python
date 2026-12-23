"""The results screen: the reveal, skipping it, and the music behind it."""

import queue

import numpy as np
import pytest

from drumgame.chart.demo import rock_beat
from drumgame.config import load_config
from drumgame.game import results_view, voices
from drumgame.game.audio import AudioEngine
from drumgame.game.results_view import REVEAL_END
from drumgame.game.screens.play import CLEAR_S, PlayScreen
from drumgame.input.keyboard_in import KeyboardInput

RATE = 44100


class Engine(AudioEngine):
    """An engine that believes it has a device; the test pulls the sound itself."""

    @property
    def is_open(self):
        return True


@pytest.fixture
def finished(monkeypatch, tmp_path):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    import pygame

    from drumgame.game.display import open_display

    pygame.display.init()
    pygame.font.init()

    class Track:
        pcm = np.full((RATE, 2), 9000, dtype=np.int16)

        def start_loading(self, rate):
            pass

    monkeypatch.setattr(voices, "results_music", lambda: Track())

    def build(audio=None):
        hits: queue.Queue = queue.Queue()
        screen = PlayScreen(
            open_display(1280, 720, False), rock_beat(bars=2), load_config(), hits,
            KeyboardInput(hits, {}), "t", False, audio,
        )  # fmt: skip
        screen.start()
        for note in screen.notes:
            screen.judge.hit(note.lane, note.time)
        screen.judge.update(1e6)
        screen.finished = True
        screen._finish_wall = 100.0
        return screen, pygame

    yield build
    pygame.quit()


def shot(screen, pg, t):
    screen.draw(0.0, 100.0 + CLEAR_S + t)
    return pg.image.tobytes(screen.screen, "RGB")


def test_the_results_move_until_the_score_is_home(finished):
    screen, pg = finished()
    frames = [shot(screen, pg, t) for t in (0.05, 1.6, 3.5, 5.0, 6.8, REVEAL_END + 0.5)]
    assert len(set(frames)) == len(frames)
    # and afterwards the page still lives: the lights sweep, the medal twinkles
    assert shot(screen, pg, 20.0) != shot(screen, pg, 21.0)


def test_the_score_is_blank_until_it_has_been_revealed(finished, monkeypatch):
    screen, pg = finished()
    words = []
    real = results_view.ui.fancy
    monkeypatch.setattr(
        results_view.ui, "fancy", lambda *a, **k: (words.append(a[2]), real(*a, **k))[1]
    )
    total = str(screen.judge.stats.score).rjust(results_view.SCORE_DIGITS, "0")
    shot(screen, pg, 1.0)
    assert total not in words and "S RANK" not in words
    words.clear()
    shot(screen, pg, REVEAL_END + 0.1)
    assert total in words and "S RANK" in words


def test_reduced_motion_shows_the_finished_page_at_once(finished):
    screen, pg = finished()
    screen.config.reduce_motion = True
    assert screen._reveal_time(100.0 + CLEAR_S) is None
    assert shot(screen, pg, 0.0) == shot(screen, pg, 3.0)
    assert not screen.skip_reveal(100.0 + CLEAR_S)


def test_the_reveal_can_be_skipped_once(finished):
    screen, _pg = finished()
    wall = 100.0 + CLEAR_S + 0.4
    assert screen.skip_reveal(wall)
    assert screen._reveal_time(wall) == pytest.approx(REVEAL_END, abs=0.01)
    assert not screen.skip_reveal(wall)


@pytest.mark.parametrize("key", ["K_RETURN", "K_SPACE", None])
def test_enter_space_and_click_skip_the_reveal(finished, monkeypatch, key):
    screen, pg = finished()
    skipped = []
    monkeypatch.setattr(screen, "skip_clear", lambda wall: False)
    monkeypatch.setattr(screen, "skip_reveal", lambda wall: skipped.append(wall) or True)
    monkeypatch.setattr(screen, "start", lambda: None)
    if key:
        pg.event.post(pg.event.Event(pg.KEYDOWN, key=getattr(pg, key), unicode="", mod=0))
    else:
        pg.event.post(pg.event.Event(pg.MOUSEBUTTONDOWN, button=1, pos=(5, 5)))
    screen.run(max_seconds=0.2)
    assert len(skipped) == 1


def test_the_music_starts_with_the_score_loops_and_gives_the_song_back(finished):
    audio = Engine(RATE, 512)
    screen, _pg = finished(audio)
    song = audio.program
    screen._results_audio(100.0 + 0.1)  # still STAGE CLEAR
    assert audio.program is song
    screen._results_audio(100.0 + CLEAR_S)
    music = audio.program
    assert music is not song and audio.playing
    assert np.abs(music[-100:]).max() > 0
    while not audio.at_end:
        audio.render(4096)
    screen._results_audio(100.0 + CLEAR_S + 2)
    assert audio.program is music and not audio.at_end  # round again
    before = screen.clock.now()
    screen._sync_audio()  # the music's position must not move the song clock
    assert screen.clock.now() == pytest.approx(before, abs=0.05)
    screen.start()  # retry
    assert audio.program is not music and len(audio.program) == len(song)


def test_no_music_with_the_volume_at_nothing(finished):
    audio = Engine(RATE, 512)
    screen, _pg = finished(audio)
    screen.config.music_volume = 0
    song = audio.program
    screen._results_audio(100.0 + CLEAR_S)
    assert audio.program is song


def test_the_track_ships_and_is_trimmed_to_loop():
    voice = voices.results_music()
    pcm = voices.trimmed(voices.load_voice(voice.path, RATE), tail=True)
    assert voice.loop and 60 * RATE < len(pcm) < 90 * RATE
    for end in (pcm[: RATE // 10], pcm[-RATE:]):
        assert np.abs(end.astype(np.int32)).max() > 300  # no dead air at either end
