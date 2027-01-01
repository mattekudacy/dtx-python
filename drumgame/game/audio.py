"""Audio: one pre-mixed buffer played on the sound card's own clock.

The click track and the backing song are mixed into a single buffer before the
song starts, so they cannot drift against each other. The device callback only
copies slices of it out. Each callback also reports "at this moment the
speakers play this part of the song", which `SongClock.observe` uses to keep
the judging on the sound card's clock rather than the CPU's.

`build_program` and the `AudioEngine` position logic have no device in them and
are tested without one; only `AudioEngine.open` and `load_music` touch
miniaudio.
"""

from __future__ import annotations

import math
import sys
import threading
import time
from collections import deque
from collections.abc import Callable, Sequence
from pathlib import Path

import numpy as np

from drumgame.game.metronome import Click, render_click_track
from drumgame.game.sounds import SoundBank

CHANNELS = 2
CALLBACKS_KEPT = 512
LATE_FACTOR = 1.5  # a callback this many buffers after the last one was late
MAX_VOICES = 24  # drum sounds playing at once; a flam of 24 is plenty
CUT_S = 0.015  # how fast a clip fades when another takes its channel
DUCK_LEVEL = 0.3  # the music's level while a voice speaks over it
DUCK_ATTACK_S = 0.12  # time constant of dipping the music...
DUCK_RELEASE_S = 0.7  # ...and of letting it back up
OBSERVATIONS_KEPT = 256  # more than a frame ever needs; old ones are stale anyway


def _as_frames(pcm: bytes) -> np.ndarray:
    return np.frombuffer(pcm, dtype=np.int16).reshape(-1, CHANNELS)


def build_program(
    rate: int,
    lead_in_s: float,
    clicks: Sequence[Click] = (),
    music: np.ndarray | None = None,
    music_start_s: float = 0.0,
    music_gain: float = 1.0,
    click_gain: float = 1.0,
) -> np.ndarray:
    """Mix the click track and the backing song into one (frames, 2) int16 buffer.

    Frame 0 is song time -`lead_in_s`. The music's own first sample lands at
    song time `music_start_s`; if that is before the buffer starts, the part
    that would play before it is dropped. The gains scale each part (0 mutes it).
    """
    click_pcm = (
        _as_frames(render_click_track(clicks, lead_in_s, rate, CHANNELS)) if clicks else None
    )
    music_at = round((music_start_s + lead_in_s) * rate)
    music_end = 0
    if music is not None and len(music):
        music_end = music_at + len(music)
    total = max(len(click_pcm) if click_pcm is not None else 0, music_end, 0)
    mix = np.zeros((total, CHANNELS), dtype=np.float32)
    if click_pcm is not None:
        mix[: len(click_pcm)] += click_pcm * np.float32(click_gain)
    if music is not None and len(music):
        skip = max(0, -music_at)
        start = max(0, music_at)
        mix[start : start + len(music) - skip] += music[skip:] * np.float32(music_gain)
    return np.clip(np.round(mix), -32768, 32767).astype(np.int16)


def load_music(path: str | Path, rate: int) -> np.ndarray:
    """Decode an audio file (wav, mp3, ogg, flac) to (frames, 2) int16 at `rate`."""
    import miniaudio

    decoded = miniaudio.decode_file(
        str(path),
        output_format=miniaudio.SampleFormat.SIGNED16,
        nchannels=CHANNELS,
        sample_rate=rate,
    )
    return np.frombuffer(decoded.samples, dtype=np.int16).reshape(-1, CHANNELS)


def mix_layers(
    base: np.ndarray, layers: Sequence[tuple[np.ndarray, float, float]], rate: int
) -> np.ndarray:
    """`base` with each (samples, seconds after base starts, gain) added to it."""
    placed = []
    for pcm, at_s, gain in layers:
        at = round(at_s * rate)
        if at < 0:
            pcm, at = pcm[-at:], 0  # what would sound before the song starts is left out
        if len(pcm):
            placed.append((pcm, at, gain))
    if not placed:
        return base
    total = max(len(base), *(at + len(pcm) for pcm, at, _ in placed))
    mix = np.zeros((total, CHANNELS), dtype=np.float32)
    mix[: len(base)] = base
    for pcm, at, gain in placed:
        mix[at : at + len(pcm)] += pcm * np.float32(gain)
    return np.clip(mix, -32768, 32767).astype(np.int16)


class AudioEngine:
    """Plays one program (see `build_program`) and reports where it is.

    Positions count frames handed to the device, so they are exact. The one
    estimate is the output latency: the time between the callback filling a
    buffer and the speakers playing it. `latency_s` uses the buffer length,
    which is close; whatever is left over is what calibration measures.
    """

    def __init__(
        self,
        sample_rate: int = 44100,
        buffer_frames: int = 1024,
        time_fn: Callable[[], float] = time.perf_counter,
    ) -> None:
        self.sample_rate = sample_rate
        self.buffer_frames = buffer_frames
        self._time_fn = time_fn
        self.error: str | None = None
        self._device = None
        self._lock = threading.Lock()
        self._program = np.zeros((0, CHANNELS), dtype=np.int16)
        self._lead_in_s = 0.0
        self._speed = 1.0
        self._pos = 0  # frames of the program already handed to the device
        self._playing = False
        self._observations: deque[tuple[float, float]] = deque(maxlen=OBSERVATIONS_KEPT)
        # For the diagnostics overlay: (start time, seconds spent, frames asked for)
        # of recent callbacks, and how many arrived late.
        self._callbacks: deque[tuple[float, float, int]] = deque(maxlen=CALLBACKS_KEPT)
        self.late_callbacks = 0
        self._voices: list[list] = []  # [samples, next frame, gain, ducks, channel]: playing now
        self._duck = 1.0  # what the program is turned down to while an announcement speaks
        self._sounds = SoundBank(sample_rate)

    @property
    def latency_s(self) -> float:
        return self.buffer_frames / self.sample_rate

    # -- the device ---------------------------------------------------------

    def open(self, backends: list | None = None) -> bool:
        """Open the default output; never raises. On failure returns False and
        sets `error`. `backends` is for tests (miniaudio's null backend)."""
        try:
            import miniaudio

            # The callback needs the GIL. Python hands it over every 5 ms by
            # default, which is as long as a small buffer, so shorten that.
            sys.setswitchinterval(0.001)
            device = miniaudio.PlaybackDevice(
                output_format=miniaudio.SampleFormat.SIGNED16,
                nchannels=CHANNELS,
                sample_rate=self.sample_rate,
                buffersize_msec=max(1, round(1000 * self.buffer_frames / self.sample_rate)),
                backends=backends,
                app_name="drumgame",
            )
            stream = self._stream()
            next(stream)  # miniaudio wants the generator already started
            device.start(stream)
        except Exception as exc:  # no backend, no device, device busy...
            self.error = str(exc) or type(exc).__name__
            self._device = None
            return False
        self._device = device
        self.error = None
        return True

    def close(self) -> None:
        if self._device is not None:
            self._device.close()
            self._device = None

    @property
    def is_open(self) -> bool:
        return self._device is not None

    # -- the program --------------------------------------------------------

    def load(self, program: np.ndarray, lead_in_s: float, speed: float = 1.0) -> None:
        """Set what to play. Frame 0 of `program` is `lead_in_s` seconds of program
        time before the song starts. If the program was stretched to `speed`
        (0.7 = 70%), its seconds are longer than the song's by 1/speed."""
        with self._lock:
            self._program = program
            self._lead_in_s = lead_in_s
            self._speed = speed
            self._pos = 0
            self._playing = False
            self._observations.clear()

    def swap(self, program: np.ndarray) -> None:
        """Replace the program without moving in it or stopping."""
        with self._lock:
            self._program = program

    def play(self, start_frame: int = 0) -> None:
        """Start from `start_frame` of the program (the beginning by default)."""
        with self._lock:
            self._pos = max(0, int(start_frame))
            self._playing = True
            self._observations.clear()

    def sound(self, lane: str) -> np.ndarray:
        """The built-in drum sound of a lane."""
        return self._sounds.get(lane)

    def play_sound(self, lane: str, gain: float = 1.0) -> None:
        """Play a drum sound over whatever else is playing, starting with the
        next buffer. Works when the program is paused or empty, too."""
        if gain <= 0:
            return
        samples = self._sounds.get(lane)
        with self._lock:
            if len(self._voices) >= MAX_VOICES:
                del self._voices[0]  # the oldest is the quietest by now
            self._voices.append([samples, 0, gain, False, None])

    def play_pcm(
        self,
        samples: np.ndarray,
        gain: float = 1.0,
        duck: bool = False,
        channel: str | None = None,
    ) -> None:
        """Play a clip of (frames, 2) int16 at the engine's rate over everything else.
        With `duck` the program (music) is turned down while it speaks and eases
        back afterwards, so a voice sits on top of the music instead of fighting it.
        A clip on a named `channel` cuts off the one already playing there."""
        if gain <= 0 or not len(samples):
            return
        with self._lock:
            if channel is not None:
                self._cut(channel)
            if len(self._voices) >= MAX_VOICES:
                del self._voices[0]
            self._voices.append([samples, 0, gain, duck, channel])

    def cut(self, channel: str) -> None:
        """Stop the clip playing on `channel`."""
        with self._lock:
            self._cut(channel)

    def _cut(self, channel: str) -> None:
        """Called with the lock held."""
        for voice in self._voices:
            if voice[4] == channel:  # a quick fade, so the cut makes no click
                n = int(self.sample_rate * CUT_S)
                rest = voice[0][voice[1] : voice[1] + n]
                ramp = np.linspace(1.0, 0.0, len(rest))[:, None]
                voice[0], voice[1] = (rest * ramp).astype(np.int16), 0
                voice[4] = None

    def pause(self) -> None:
        with self._lock:
            self._playing = False
            self._observations.clear()

    def resume(self) -> None:
        with self._lock:
            self._playing = True
            self._observations.clear()

    def stop(self) -> None:
        self.pause()

    @property
    def program(self) -> np.ndarray | None:
        """The program loaded last, so a caller can tell whether it is still the one playing."""
        return self._program

    @property
    def playing(self) -> bool:
        return self._playing

    @property
    def at_end(self) -> bool:
        """True once everything in the program has been handed to the device."""
        return self._pos >= len(self._program)

    def heard(self, now: float) -> float | None:
        """The song time the speakers are playing at `now` (perf time), or None
        before the first buffer. For pictures that move with the music."""
        try:
            song, stamp = self._observations[-1]
        except IndexError:
            return None
        return song + (now - stamp) * self._speed

    def drain_observations(self) -> list[tuple[float, float]]:
        """(song time, perf time) pairs since the last call, oldest first: at
        that perf time the speakers play that song time (latency taken off)."""
        out = []
        while True:
            try:
                out.append(self._observations.popleft())
            except IndexError:
                return out

    # -- the audio thread ---------------------------------------------------

    def _stream(self):
        frames = yield b""  # miniaudio primes the generator, then sends frame counts
        while True:
            frames = yield self.render(frames)

    def callback_log(self) -> tuple[tuple[float, float, int], ...]:
        """Recent callbacks as (start time, seconds spent, frames asked for)."""
        return tuple(self._callbacks)

    def render(self, frames: int) -> np.ndarray:
        """The next `frames` frames. Runs on the audio thread; keep it cheap."""
        stamp = self._time_fn()
        if self._callbacks:
            last_stamp, _, last_frames = self._callbacks[-1]
            if stamp - last_stamp > LATE_FACTOR * last_frames / self.sample_rate:
                self.late_callbacks += 1
        out = self._render(frames, stamp)
        self._callbacks.append((stamp, self._time_fn() - stamp, frames))
        return out

    def _render(self, frames: int, stamp: float) -> np.ndarray:
        out = np.zeros((frames, CHANNELS), dtype=np.int16)
        with self._lock:
            self._update_duck(frames)
            if self._playing:
                pos = self._pos
                chunk = self._program[pos : pos + frames]
                if self._duck < 0.999:
                    chunk = (chunk * self._duck).astype(np.int16)
                out[: len(chunk)] = chunk
                self._pos = pos + frames  # keeps counting past the end, so the clock keeps going
                self._observations.append(
                    (
                        (pos / self.sample_rate - self._lead_in_s - self.latency_s) * self._speed,
                        stamp,
                    )
                )
            if self._voices:
                out = self._mix_voices(out)
        return out

    def _update_duck(self, frames: int) -> None:
        """Ease the program level toward DUCK_LEVEL while a ducking voice plays and
        back to 1 after it. Called with the lock held, once per buffer."""
        speaking = any(v[3] and v[1] < len(v[0]) for v in self._voices)
        target = DUCK_LEVEL if speaking else 1.0
        tau = DUCK_ATTACK_S if target < self._duck else DUCK_RELEASE_S
        self._duck += (target - self._duck) * (1.0 - math.exp(-frames / self.sample_rate / tau))

    def _mix_voices(self, out: np.ndarray) -> np.ndarray:
        """Add every playing sound into `out` and drop the ones that finished.
        Called with the lock held."""
        mixed = out.astype(np.int32)
        alive = []
        for voice in self._voices:
            samples, at, gain = voice[0], voice[1], voice[2]
            chunk = samples[at : at + len(out)]
            mixed[: len(chunk)] += (chunk * gain).astype(np.int32)
            voice[1] = at + len(out)
            if voice[1] < len(samples):
                alive.append(voice)
        self._voices = alive
        return np.clip(mixed, -32768, 32767).astype(np.int16)
