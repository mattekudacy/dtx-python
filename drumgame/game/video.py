"""The song's video on the stage, decoded by the `ffmpeg` program.

FFmpeg runs as its own process and writes plain frames down a pipe, so decoding
never holds up the game. A thread reads them into a short queue, and the game
takes whichever frame belongs to the current song time without ever waiting:
if the decoder is behind, the last frame stays up.
"""

from __future__ import annotations

import contextlib
import functools
import os
import queue
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable
from pathlib import Path

import pygame

FPS = 24
QUEUE = 6  # frames read ahead
BACK_S = 0.25  # a step back bigger than this (a retry, a loop) starts over
BEHIND_S = 5.0  # so does falling this far behind
# Where Homebrew (Apple silicon, then Intel) and MacPorts put programs.
MAC_DIRS = ("/opt/homebrew/bin", "/usr/local/bin", "/opt/local/bin")

Command = Callable[[Path, tuple[int, int], float, float, bool], list[str]]


@functools.lru_cache(maxsize=1)
def ffmpeg_path() -> str | None:
    """The FFmpeg to use: the system's, else the one `imageio-ffmpeg` carries."""
    found = shutil.which("ffmpeg")
    if not found and sys.platform == "darwin":
        # An app opened from Finder does not get the terminal's PATH.
        found = shutil.which("ffmpeg", path=os.pathsep.join(MAC_DIRS))
    if found:
        return found
    try:
        import imageio_ffmpeg

        return str(imageio_ffmpeg.get_ffmpeg_exe())
    except (ImportError, RuntimeError, OSError):
        return None


def ffmpeg_command(
    path: Path, size: tuple[int, int], start: float, brightness: float, fill: bool
) -> list[str]:
    """`fill` covers the whole of `size`, cropping the edges; otherwise the whole
    picture is shown, with black bars if the shape differs."""
    w, h = size
    fit = (
        f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}"
        if fill
        else f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:-1:-1"
    )
    filters = f"fps={FPS},{fit}"
    if brightness < 1.0:
        b = f"{brightness:.2f}"
        filters += f",colorchannelmixer=rr={b}:gg={b}:bb={b}"
    seek = ["-ss", f"{start:.3f}"] if start > 0 else []
    return [
        ffmpeg_path() or "ffmpeg", "-v", "quiet", "-nostdin",
        "-protocol_whitelist", "file,pipe",  # a downloaded file may not fetch anything
        *seek, "-i", f"file:{path}", "-an", "-sn", "-vf", filters,
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ]  # fmt: skip


class _Decoder:
    """One run of FFmpeg from `start` seconds."""

    def __init__(self, command: list[str], frame_bytes: int, start: float) -> None:
        self.frames: queue.Queue[tuple[float, bytes] | None] = queue.Queue(QUEUE)
        self._stop = threading.Event()
        self._process = subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
            # or the installed Windows app would flash up a console window
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )  # fmt: skip
        self._thread = threading.Thread(target=self._read, args=(frame_bytes, start), daemon=True)
        self._thread.start()

    def _put(self, item: tuple[float, bytes] | None) -> None:
        while not self._stop.is_set():
            with contextlib.suppress(queue.Full):
                self.frames.put(item, timeout=0.05)
                return

    def _read(self, frame_bytes: int, start: float) -> None:
        out = self._process.stdout
        assert out is not None
        n = 0
        with contextlib.suppress(OSError, ValueError):
            while not self._stop.is_set():
                data = out.read(frame_bytes)
                if len(data) < frame_bytes:
                    break
                self._put((start + n / FPS, data))
                n += 1
        self._put(None)  # no more

    def close(self) -> None:
        self._stop.set()
        self._process.kill()
        self._thread.join(2.0)
        if self._process.stdout is not None:
            self._process.stdout.close()
        self._process.wait()


class VideoPlayer:
    def __init__(
        self,
        path: Path,
        size: tuple[int, int],
        brightness: float = 1.0,
        fill: bool = True,
        command: Command = ffmpeg_command,
    ) -> None:
        self.path, self.size = Path(path), size
        self.brightness, self.fill = brightness, fill
        self._command = command
        self._decoder: _Decoder | None = None
        self._failed = False  # FFmpeg could not be started
        self._start = 0.0
        self._next: tuple[float, bytes] | None = None
        self._time: float | None = None  # of the frame on show
        self._ended = False
        self.surface: pygame.Surface | None = None

    def _restart(self, t: float) -> None:
        self.close()
        self._start, self._time, self._next, self._ended = t, None, None, False
        w, h = self.size
        try:
            args = self._command(self.path, self.size, t, self.brightness, self.fill)
            self._decoder = _Decoder(args, w * h * 3, t)
        except OSError:
            self._failed = True

    def _take(self) -> None:
        if self._next is None and self._decoder is not None and not self._ended:
            with contextlib.suppress(queue.Empty):
                self._next = self._decoder.frames.get_nowait()
                self._ended = self._next is None

    def frame_at(self, t: float) -> pygame.Surface | None:
        """The picture for `t` seconds into the video, or None before the first
        one has arrived. Never waits."""
        t = max(0.0, t)
        if self._failed:
            return None
        shown = self._start if self._time is None else self._time
        behind = self._time is not None and not self._ended and t > self._time + BEHIND_S
        if self._decoder is None or t < shown - BACK_S or behind:
            self._restart(t)
        newest: tuple[float, bytes] | None = None
        self._take()
        while self._next is not None and self._next[0] <= t + 0.5 / FPS:
            newest, self._next = self._next, None
            self._take()
        if newest is not None:
            self._time = newest[0]
            self.surface = pygame.image.frombuffer(newest[1], self.size, "RGB").convert()
        return self.surface

    def close(self) -> None:
        if self._decoder is not None:
            self._decoder.close()
            self._decoder = None
