"""Song videos: the chart's lines, the player, and the stage."""

from __future__ import annotations

import os
import queue
import shutil
import subprocess
import sys
import time

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import pygame
import pytest

from drumgame.chart.importers.dtx import import_dtx
from drumgame.chart.model import Chart
from drumgame.config import load_config
from drumgame.game import video
from drumgame.game.screens import play as play_module
from drumgame.game.screens.play import PlayScreen
from drumgame.input.keyboard_in import KeyboardInput
from drumgame.main import find_chart_video

SIZE = (8, 6)


def fake(path, size, start, brightness, fill):
    """A stand-in for FFmpeg: 48 frames, frame n filled with start*24 + n."""
    first, length = round(start * video.FPS), size[0] * size[1] * 3
    code = (
        "import sys\n"
        f"for n in range(48): sys.stdout.buffer.write(bytes([({first} + n) % 256]) * {length})"
    )
    return [sys.executable, "-I", "-c", code]


@pytest.fixture(autouse=True)
def display():
    pygame.init()
    pygame.display.set_mode((64, 64))
    yield
    pygame.quit()


def wait_for(player, t, level):
    deadline = time.time() + 10
    while time.time() < deadline:
        frame = player.frame_at(t)
        if frame is not None and frame.get_at((0, 0))[0] == level:
            return
        time.sleep(0.005)
    raise AssertionError(f"frame {level} never came")


def test_the_player_follows_the_time_and_starts_over_on_a_step_back(tmp_path):
    player = video.VideoPlayer(tmp_path / "a.mp4", SIZE, command=fake)
    try:
        wait_for(player, 0.0, 0)
        wait_for(player, 1.0, 24)
        first = player._decoder
        wait_for(player, 1.0, 24)  # paused: nothing moves on
        assert player._decoder is first
        wait_for(player, 0.5, 12)  # a loop went back
        assert player._decoder is not first
        wait_for(player, 2.4, 58)
        wait_for(player, 4.0, 59)  # the end: the last frame stays
        deadline = time.time() + 10
        while not player._ended and time.time() < deadline:
            player.frame_at(4.0)
            time.sleep(0.005)
        second = player._decoder
        wait_for(player, 200.0, 59)
        assert player._decoder is second
    finally:
        player.close()


def test_a_missing_ffmpeg_shows_nothing(tmp_path):
    player = video.VideoPlayer(tmp_path / "a.mp4", SIZE, command=lambda *a: ["/no/such/ffmpeg"])
    assert player.frame_at(0.0) is None
    assert player.frame_at(1.0) is None
    player.close()


def test_the_command_keeps_downloaded_files_off_the_network(tmp_path):
    args = video.ffmpeg_command(tmp_path / "a.mp4", (320, 180), 2.0, 0.5, True)
    assert args[args.index("-protocol_whitelist") + 1] == "file,pipe"
    assert args[args.index("-ss") + 1] == "2.000"
    assert "colorchannelmixer" in args[args.index("-vf") + 1]
    window = video.ffmpeg_command(tmp_path / "a.mp4", (320, 180), 0.0, 1.0, False)
    assert "-ss" not in window and "pad=" in window[window.index("-vf") + 1]


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="FFmpeg is not installed")
def test_a_real_video_is_decoded(tmp_path):
    clip = tmp_path / "a.avi"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=red:s=64x36:d=1", str(clip)],
        check=True,
    )
    player = video.VideoPlayer(clip, (32, 18))
    try:
        deadline = time.time() + 20
        while player.frame_at(0.0) is None and time.time() < deadline:
            time.sleep(0.01)
        r, g, b, _ = player.surface.get_at((16, 9))
        assert r > 200 and g < 60 and b < 60
    finally:
        player.close()


def dtx(tmp_path, body):
    (tmp_path / "bg.mp4").write_bytes(b"x")
    path = tmp_path / "a.dtx"
    path.write_text("#BPM: 120\n#00013: 01\n" + body)
    return path


def test_the_chart_says_when_its_video_starts(tmp_path):
    path = dtx(tmp_path, "#AVI01: BG.MP4\n#00154: 01\n")
    chart = import_dtx(path).chart
    assert chart.video is not None and chart.video.file == "bg.mp4"
    assert chart.video.offset_ms == pytest.approx(2000.0)
    assert Chart.from_dict(chart.to_dict()).video == chart.video
    assert find_chart_video(chart, str(path)) == path.parent / "bg.mp4"
    assert find_chart_video(chart, None) is None


def test_a_video_left_out_of_the_download_is_no_video(tmp_path):
    r = import_dtx(dtx(tmp_path, "#AVI01: gone.mp4\n#00054: 01\n"))
    assert r.chart.video is None and not r.warnings


class Player:
    """Records what the stage asks for and hands back a red picture."""

    made: list = []

    def __init__(self, path, size, brightness, fill):
        self.size, self.brightness, self.fill = size, brightness, fill
        self.times: list = []
        self.closed = False
        Player.made.append(self)

    def frame_at(self, t):
        self.times.append(t)
        picture = pygame.Surface(self.size)
        picture.fill((255, 0, 0))
        return picture

    def close(self):
        self.closed = True


def stage(tmp_path, mode, monkeypatch):
    monkeypatch.setattr(play_module, "VideoPlayer", Player)
    Player.made = []
    config = load_config()
    config.song_video = mode
    chart = import_dtx(dtx(tmp_path, "#AVI01: bg.mp4\n#00154: 01\n")).chart
    hits: queue.Queue = queue.Queue()
    screen = PlayScreen(
        pygame.display.set_mode((1280, 720)), chart, config, hits, KeyboardInput(hits, {}), "t",
        video_path=tmp_path / "bg.mp4",
    )  # fmt: skip
    screen.start()
    return screen


@pytest.mark.parametrize("mode", ["background", "window"])
def test_the_stage_shows_the_video_from_its_chip_on(tmp_path, mode, monkeypatch):
    screen = stage(tmp_path, mode, monkeypatch)
    screen.draw(1.0, 0.0)
    assert not Player.made  # not yet
    screen.draw(3.0, 0.0)
    (player,) = Player.made
    assert player.times == [pytest.approx(1.0)]
    assert screen.highway.see_through == (mode == "background")
    if mode == "background":
        assert player.size == (1280, 720) and player.fill and player.brightness == 0.55
        assert screen.screen.get_at((2, 2))[:3] == (255, 0, 0)
    else:
        assert player.size == (screen.side.w, screen.side.w * 9 // 16) and not player.fill
        assert screen.screen.get_at((screen.side.centerx, screen.side.top + 200))[0] == 255
    screen.close_video()
    assert player.closed


def test_video_off_never_opens_it(tmp_path, monkeypatch):
    screen = stage(tmp_path, "off", monkeypatch)
    screen.draw(3.0, 0.0)
    assert not Player.made


@pytest.mark.parametrize(("platform", "found"), [("darwin", True), ("linux", False)])
def test_a_mac_app_looks_where_homebrew_puts_ffmpeg(monkeypatch, tmp_path, platform, found):
    program = tmp_path / "ffmpeg"
    program.write_text("")
    program.chmod(0o755)
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))  # what Finder gives lacks Homebrew
    monkeypatch.setattr(video, "MAC_DIRS", (str(tmp_path),))
    monkeypatch.setattr(video.sys, "platform", platform)
    monkeypatch.setitem(sys.modules, "imageio_ffmpeg", None)  # as in the installed app
    assert video.ffmpeg_path.__wrapped__() == (str(program) if found else None)
