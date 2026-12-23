"""Synthesised drum sounds, one per lane, so a keyboard player hears a hit.

Nothing is loaded from disk: each sound is a few lines of maths (a pitched sweep
for drums, filtered noise for cymbals), generated once the first time it is
needed and then kept. They are plain and short on purpose; they confirm that a
key was a hit, they do not try to be a drum kit.
"""

from __future__ import annotations

import numpy as np

from drumgame.lanes import LANES

PEAK = 0.7  # of full scale, so several at once do not clip at once


def _t(rate: int, seconds: float) -> np.ndarray:
    return np.arange(int(rate * seconds)) / rate


def _noise(n: int, seed: int) -> np.ndarray:
    return np.random.default_rng(seed).uniform(-1.0, 1.0, n)


def _bright(x: np.ndarray, times: int = 1) -> np.ndarray:
    """Remove the low end of `x` (a crude high-pass), for the hiss of cymbals."""
    for _ in range(times):
        x = np.diff(x, prepend=0.0)
    return x


def _sweep(rate: int, seconds: float, f_start: float, f_end: float, decay: float) -> np.ndarray:
    """A sine gliding from `f_start` to `f_end` Hz while it fades."""
    t = _t(rate, seconds)
    freq = f_end + (f_start - f_end) * np.exp(-t * 18)
    phase = 2 * np.pi * np.cumsum(freq) / rate
    return np.sin(phase) * np.exp(-t * decay)


def _tone(lane: str, rate: int, seed: int) -> np.ndarray:
    if lane == "kick":
        body = _sweep(rate, 0.28, 130, 46, 11)
        click = _bright(_noise(len(body), seed)) * np.exp(-_t(rate, 0.28) * 300) * 0.25
        return body + click
    if lane == "snare":
        t = _t(rate, 0.22)
        return _bright(_noise(len(t), seed)) * np.exp(-t * 22) * 0.6 + _sweep(
            rate, 0.22, 230, 170, 30
        )
    if lane in ("tom_hi", "tom_mid", "tom_floor"):
        f = {"tom_hi": 240, "tom_mid": 170, "tom_floor": 115}[lane]
        return _sweep(rate, 0.4, f * 1.35, f, 9)
    if lane == "hihat":
        t = _t(rate, 0.09)
        return _bright(_noise(len(t), seed), 2) * np.exp(-t * 48)
    if lane == "hh_pedal":
        t = _t(rate, 0.07)
        return (
            _bright(_noise(len(t), seed)) * np.exp(-t * 60) * 0.7
            + _sweep(rate, 0.07, 120, 90, 50) * 0.5
        )
    if lane in ("crash_l", "crash_r"):
        t = _t(rate, 1.0)
        return _bright(_noise(len(t), seed), 2) * np.exp(-t * 4.5)
    if lane == "ride":
        t = _t(rate, 0.8)
        hiss = _bright(_noise(len(t), seed), 2) * np.exp(-t * 7) * 0.6
        bell = np.sin(2 * np.pi * 2650 * t) * np.exp(-t * 9) * 0.5
        return hiss + bell
    raise KeyError(lane)


UI_SOUNDS = ("move", "select", "back", "deny")
UI_PEAK = 0.5
LOCK_PEAK = 0.8  # choosing a song is the big moment of the menus


def _blip(rate: int, seconds: float, f_start: float, f_end: float, decay: float) -> np.ndarray:
    """A short sine glide with a 3 ms attack, so it starts without a click."""
    n = int(rate * seconds)
    t = np.arange(n) / rate
    freq = np.linspace(f_start, f_end, n)
    wave = np.sin(2 * np.pi * np.cumsum(freq) / rate) * np.exp(-t * decay)
    attack = min(n, max(1, int(rate * 0.003)))
    wave[:attack] *= np.linspace(0.0, 1.0, attack)
    release = min(n, max(1, int(rate * 0.004)))  # and a short fade out, so it ends without a click
    wave[-release:] *= np.linspace(1.0, 0.0, release)
    return wave


def _latch(rate: int, seconds: float, seed: int, decay: float) -> np.ndarray:
    """A short mechanical click: a burst of high-passed noise that dies at once."""
    n = int(rate * seconds)
    t = np.arange(n) / rate
    burst = _bright(_noise(n, seed), 2) * np.exp(-t * decay)
    attack = max(1, int(rate * 0.0008))
    burst[:attack] *= np.linspace(0.0, 1.0, attack)  # no pop at the very start
    burst[-max(1, int(rate * 0.002)) :] *= 0.0
    return burst / max(1e-9, float(np.abs(burst).max()))


def _lock_in(rate: int) -> np.ndarray:
    """The select sound: a latch clicking shut ("ka-chk"), a low thump for weight,
    then a bright fifth ringing on top, so a choice feels locked in."""
    out = np.zeros(int(rate * 0.28))

    def put(wave: np.ndarray, at_s: float, gain: float) -> None:
        i = int(rate * at_s)
        out[i : i + len(wave)] += wave[: len(out) - i] * gain

    put(_latch(rate, 0.012, 7, 500), 0.0, 0.9)  # the latch closes...
    put(_latch(rate, 0.010, 11, 700), 0.045, 0.7)  # ...and catches
    put(_blip(rate, 0.11, 190, 70, 38), 0.0, 1.0)  # thump
    put(_blip(rate, 0.22, 1319, 1319, 17), 0.05, 0.42)  # E6
    put(_blip(rate, 0.22, 1976, 1976, 19), 0.055, 0.34)  # B6, a fifth above
    put(_blip(rate, 0.10, 2637, 2637, 40), 0.05, 0.16)  # sparkle on top
    return out


def _echo(rate: int, seconds: float, seed: int) -> np.ndarray:
    """How a big hall answers a click: noise that fades over `seconds`, starting
    a moment late and losing its top end, as a room does."""
    t = _t(rate, seconds)
    hall = _noise(len(t), seed) * np.exp(-t * 5.2 / seconds)
    width = max(1, rate // 9000)
    hall = np.convolve(hall, np.ones(width) / width, mode="same")
    hall[: int(rate * 0.018)] = 0.0
    return hall / float(np.sqrt((hall**2).sum()))


def lock_on(rate: int) -> np.ndarray:
    """A song locked in: a bolt slams home, a low boom and a rising chord land on
    it, and the hall rings on. Stereo floats, the two sides echoing differently."""
    n, tail = int(rate * 0.5), 1.6
    dry = np.zeros(n)

    def put(wave: np.ndarray, at_s: float, gain: float) -> None:
        i = int(rate * at_s)
        dry[i : i + len(wave)] += wave[: n - i] * gain

    put(_latch(rate, 0.014, 7, 420), 0.0, 0.7)  # the bolt slides...
    put(_latch(rate, 0.024, 11, 220), 0.07, 1.0)  # ...and slams
    put(_blip(rate, 0.36, 150, 44, 11), 0.07, 1.1)  # boom
    for i, freq in enumerate((659, 988, 1319, 1976)):  # E5 B5 E6 B6
        put(_blip(rate, 0.32, freq, freq, 9), 0.075 + i * 0.012, 0.26)
    size = n + int(rate * tail)
    wave = np.fft.rfft(dry, size)
    sides = []
    for seed in (3, 4):
        wet = np.fft.irfft(wave * np.fft.rfft(_echo(rate, tail, seed), size), size)
        mixed = 0.75 * wet
        mixed[:n] += dry
        fade = int(rate * 0.25)
        mixed[-fade:] *= np.linspace(1.0, 0.0, fade)
        sides.append(mixed)
    return np.stack(sides, axis=1)


def _ui_tone(name: str, rate: int) -> np.ndarray:
    if name == "move":
        return _blip(rate, 0.035, 1500, 1300, 90)
    if name == "select":
        return _lock_in(rate)
    if name == "back":
        return _blip(rate, 0.09, 900, 520, 35)
    if name == "deny":
        low = _blip(rate, 0.11, 150, 130, 25)
        return low + _blip(rate, 0.11, 450, 390, 25) / 3  # a third harmonic: buzzier
    raise KeyError(name)


def synth(lane: str, rate: int) -> np.ndarray:
    """The sound for `lane` (or a menu sound name) as (frames, 2) int16 at `rate`."""
    if lane == "lock":
        both = lock_on(rate)
        both = both * (LOCK_PEAK / float(np.abs(both).max()))
        return np.round(both * 32767).astype(np.int16)
    if lane in UI_SOUNDS:
        mono = _ui_tone(lane, rate)
        mono = mono * (UI_PEAK / max(1e-9, float(np.abs(mono).max())))
        pcm = np.round(mono * 32767).astype(np.int16)
        return np.repeat(pcm[:, None], 2, axis=1)
    if lane not in LANES:
        raise KeyError(lane)
    seed = LANES.index(lane) + 1
    mono = _tone(lane, rate, seed)
    mono = mono * (PEAK / max(1e-9, float(np.abs(mono).max())))
    pcm = np.round(mono * 32767).astype(np.int16)
    return np.repeat(pcm[:, None], 2, axis=1)


class SoundBank:
    """The synthesised sounds at one sample rate, made on first use."""

    def __init__(self, rate: int) -> None:
        self.rate = rate
        self._sounds: dict[str, np.ndarray] = {}

    def get(self, lane: str) -> np.ndarray:
        if lane not in self._sounds:
            self._sounds[lane] = synth(lane, self.rate)
        return self._sounds[lane]
