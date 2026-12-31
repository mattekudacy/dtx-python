"""The overlay video of a run."""

import queue
import sys
import wave

import numpy as np
import pygame
import pytest

from drumgame.chart.demo import rock_beat
from drumgame.config import load_config
from drumgame.game import overlay
from drumgame.game.display import open_display
from drumgame.game.screens.play import PlayScreen
from drumgame.input.keyboard_in import KeyboardInput

SMALL = (640, 360)

# Stands in for FFmpeg: swallow the frames, write their size to the output.
FAKE = "import sys; n = len(sys.stdin.buffer.read()); open(sys.argv[1], 'w').write(str(n))"
BROKEN = "import sys; sys.exit('no such encoder')"


@pytest.fixture(autouse=True)
def headless(monkeypatch, tmp_path):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    pygame.init()
    yield
    pygame.quit()


def fake_ffmpeg(monkeypatch, script=FAKE):
    monkeypatch.setattr(
        overlay, "command", lambda ff, size, sound, out, clear: [sys.executable, "-c", script, out]
    )
    monkeypatch.setattr(overlay, "ffmpeg_path", lambda: "ffmpeg")


def finished(**kwargs):
    """A play screen at the end of a one bar run that hit every note."""
    hits: queue.Queue = queue.Queue()
    screen = PlayScreen(
        open_display(1280, 720, False), rock_beat(bars=1, bpm=240), load_config(), hits,
        KeyboardInput(hits, {}), "test", True, **kwargs,
    )  # fmt: skip
    screen.start()
    screen.recorded[:] = [(n.time, n.lane) for n in screen.notes]
    screen.finished, screen._finish_wall = True, None
    return screen


def run_of(screen):
    screen.open_export()
    return screen.export_panel.run


def test_the_overlay_is_clear_except_for_the_game():
    screen = finished()
    run = run_of(screen)
    painter = overlay.Painter(run, screen.config, overlay.Options(side="right"), SMALL)
    frame = painter.frame(run.end)
    assert frame.get_at((10, 350)).a == 0  # your footage shows here
    assert frame.get_at((painter.highway.rect.centerx, 350)).a > 0
    assert painter.judge.stats.perfect == len(screen.notes)
    assert painter.judge.stats.miss == 0


@pytest.mark.parametrize("side", overlay.SIDES)
def test_the_score_never_covers_the_lanes(side):
    screen = finished()
    painter = overlay.Painter(run_of(screen), screen.config, overlay.Options(side=side), SMALL)
    assert not painter.card.colliderect(painter.highway.rect)
    assert pygame.Rect((0, 0), SMALL).contains(painter.card)


def test_the_black_one_is_opaque():
    screen = finished()
    options = overlay.Options(background="black")
    frame = overlay.Painter(run_of(screen), screen.config, options, SMALL).frame(-1.0)
    assert tuple(frame.get_at((10, 350))) == (0, 0, 0, 255)


def test_the_sound_runs_the_length_of_the_video():
    screen = finished()
    run = run_of(screen)
    rate = screen.config.sample_rate
    length = round((run.lead_in + run.end) * rate)
    clicks = overlay.soundtrack(run, screen.config, "clicks")
    drums = overlay.soundtrack(run, screen.config, "drums")
    assert len(clicks) == len(drums) == length
    after_count_in = round(run.lead_in * rate) + rate // 100
    assert not clicks[after_count_in:].any()
    assert drums[after_count_in:].any()


def test_the_song_is_left_out_on_request():
    screen = finished()
    run = run_of(screen)
    run.music = np.full((screen.config.sample_rate, 2), 1000, dtype=np.int16)
    at = round((run.lead_in + 0.9) * screen.config.sample_rate)
    assert overlay.soundtrack(run, screen.config, "song")[at].any()
    assert not overlay.soundtrack(run, screen.config, "clicks")[at].any()


def test_file_names_are_safe():
    name = overlay.file_name('AC/DC: "T.N.T"?', "clear")
    assert name.endswith(".mov") and not set('/\\:"?') & set(name)
    assert overlay.file_name("...", "black").startswith("song ")


def test_a_video_is_written(monkeypatch, tmp_path):
    fake_ffmpeg(monkeypatch)
    screen = finished()
    run = run_of(screen)
    export = overlay.Export(run, screen.config, overlay.Options(), tmp_path, SMALL)
    export.step(0.0)
    assert export.written == 1 and not export.done
    while not export.done:
        export.step(1.0)
        assert not export.error
    assert int(export.path.read_text()) == export.total * SMALL[0] * SMALL[1] * 4
    assert list(tmp_path.glob("*.part")) == []


def test_a_failure_says_why_and_leaves_nothing(monkeypatch, tmp_path):
    fake_ffmpeg(monkeypatch, BROKEN)
    screen = finished()
    folder = tmp_path / "videos"
    export = overlay.Export(run_of(screen), screen.config, overlay.Options(), folder, SMALL)
    while not export.error:
        export.step(1.0)
        assert not export.done
    assert "no such encoder" in export.error
    assert list(folder.iterdir()) == []


def test_the_panel_chooses_starts_and_cancels(monkeypatch, tmp_path):
    fake_ffmpeg(monkeypatch)
    screen = finished()
    screen.open_export()
    panel = screen.export_panel
    panel.folder = tmp_path / "videos"
    screen.draw(screen.finish_time, 100.0)
    for key in (pygame.K_RIGHT, pygame.K_DOWN, pygame.K_RIGHT, pygame.K_DOWN, pygame.K_LEFT):
        panel.key(key)
    assert panel.options == overlay.Options("left", "black", "clicks")
    panel.click(panel._rects[0].center)
    assert panel.options.side == "middle"
    panel.click(panel._rects[-1].center)  # Start
    assert panel.busy
    panel.step()
    screen.draw(screen.finish_time, 100.0)
    panel.key(pygame.K_ESCAPE)
    assert panel.closed
    assert list(panel.folder.iterdir()) == []


def test_the_panel_says_when_ffmpeg_is_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(overlay, "ffmpeg_path", lambda: None)
    screen = finished()
    screen.open_export()
    screen.export_panel.key(pygame.K_RETURN)
    assert "FFmpeg" in screen.export_panel.message
    screen.draw(screen.finish_time, 100.0)


def test_only_a_straight_run_can_be_made_into_a_video():
    screen = finished()
    assert screen.can_export and "V make video" in screen._results_hints()
    screen.used_practice = True
    screen.open_export()
    assert screen.export_panel is None and "V make video" not in screen._results_hints()


def test_v_opens_the_card_and_escape_closes_it():
    screen = finished()
    screen.open_export()
    escape = pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE)
    assert screen._export_event(escape)
    assert screen.export_panel is None
    assert not screen._export_event(escape)


def test_a_real_video_has_sound_and_picture(tmp_path):
    if overlay.ffmpeg_path() is None:
        pytest.skip("no FFmpeg here")
    screen = finished()
    run = run_of(screen)
    run.end = 0.0  # just the count-in
    for background in overlay.BACKGROUNDS:
        options = overlay.Options(background=background)
        export = overlay.Export(run, screen.config, options, tmp_path, SMALL)
        while not export.done:
            export.step(1.0)
            assert not export.error, export.error
        assert export.path.stat().st_size > 1000


def test_the_soundtrack_reaches_ffmpeg_as_a_wav(monkeypatch, tmp_path):
    seen = {}

    def command(ff, size, sound, out, clear):
        with wave.open(str(sound)) as f:
            seen["shape"] = (f.getnchannels(), f.getframerate())
        return [sys.executable, "-c", FAKE, out]

    fake_ffmpeg(monkeypatch)
    monkeypatch.setattr(overlay, "command", command)
    screen = finished()
    export = overlay.Export(run_of(screen), screen.config, overlay.Options(), tmp_path, SMALL)
    export.cancel()
    assert seen["shape"] == (2, screen.config.sample_rate)
