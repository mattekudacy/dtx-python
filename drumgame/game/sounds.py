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


def _ui_tone(name: str, rate: int) -> np.ndarray:
    if name == "move":
        return _blip(rate, 0.035, 1500, 1300, 90)
    if name == "select":
        first = _blip(rate, 0.07, 880, 880, 30)
        second = _blip(rate, 0.12, 1320, 1320, 26)
        out = np.zeros(len(first) + len(second) - int(rate * 0.02))
        out[: len(first)] += first
        out[len(first) - int(rate * 0.02) :] += second
        return out
    if name == "back":
        return _blip(rate, 0.09, 900, 520, 35)
    if name == "deny":
        low = _blip(rate, 0.11, 150, 130, 25)
        return low + _blip(rate, 0.11, 450, 390, 25) / 3  # a third harmonic: buzzier
    raise KeyError(name)


def synth(lane: str, rate: int) -> np.ndarray:
    """The sound for `lane` (or a menu sound name) as (frames, 2) int16 at `rate`."""
    if lane in UI_SOUNDS:
        mono = _ui_tone(lane, rate)
        mono = mono * (UI_PEAK / max(1e-9, float(np.abs(mono).max())))
        pcm = np.round(mono * 32767).astype(np.int16)
        return np.repeat(pcm[:, None], 2, axis=1)
    """The sound for `lane` as (frames, 2) int16 at `rate`."""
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
